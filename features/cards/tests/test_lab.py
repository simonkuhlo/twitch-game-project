"""The combat lab: looks, the fights to look at, and the page's API."""

import asyncio
import os
import re
import threading
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import get_args

import httpx2
import pytest
from fastapi import FastAPI
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, expect, sync_playwright

from tg_feature_cards import CardsGame
from tg_feature_cards.domain.combat import Attack
from tg_feature_cards.duels.replay import DATA_VERSION
from tg_feature_cards.lab.fights import load_fights, showcase
from tg_feature_cards.lab.look import PARTS, STANDARD, STYLED, Look, look_of, template_of
from tg_feature_cards.lab.server import create_lab
from tg_runtime import EmbeddedServer

FEATURE = STANDARD.parent.parent


def test_the_game_has_the_standard_look():
    assert STANDARD.read_text(encoding="utf-8") == template_of(Look()), (
        "outdated: run `uv run tgame-combat-lab --standard`"
    )


def test_every_choice_has_a_style_and_no_style_is_left_over():
    choices = {
        f"{option}-{choice}.css"
        for option in STYLED
        for choice in get_args(Look.model_fields[option].annotation)
    }
    assert choices | {"base.css"} == {path.name for path in PARTS.glob("*.css")}


def test_an_exported_look_can_be_opened_again():
    look = Look(layout="corner", corner="top-left", scale=0.75, gap=1.5, shots="muzzle")
    text = template_of(look)
    assert look_of(text) == look
    assert "[[" not in text, "all choices are filled in"
    assert 'data-corner="top-left"' in text
    assert "--scale: 0.75; --gap: 1.5" in text


@pytest.mark.parametrize(
    "text",
    [
        "<p>my own template</p>",
        template_of(Look()).replace('"layout": "compact"', '"layout": "gone"'),
        "<!-- combat-lab {broken} -->",
    ],
)
def test_other_templates_are_not_opened(text: str):
    assert look_of(text) is None


def test_the_showcase_has_every_attack_of_the_weapons_there_are(demo_game: CardsGame):
    fight = showcase(demo_game)
    attacks = [event for event in fight.result.timeline if isinstance(event, Attack)]
    assert len(attacks) == len(fight.captions)
    assert len(attacks) % 4 == 0
    assert attacks
    outcomes = [(a.hit, a.blocked, a.crit) for a in attacks[:4]]
    assert outcomes == [
        (False, False, False),
        (True, True, False),
        (True, False, False),
        (True, False, True),
    ]
    times = [event.t for event in fight.result.timeline]
    assert times == sorted(times)


def test_fights_with_missing_cards_are_left_out(demo_game: CardsGame, tmp_path: Path):
    path = tmp_path / "fights.toml"
    path.write_text(
        """
        [[fights]]
        name = "Works"
        seed = 1
        sides = [["A = gunslinger:"], ["B = gunslinger:", "C = gunslinger:"]]
        [[fights]]
        name = "Missing"
        seed = 1
        sides = [["A = nobody:"], ["B = gunslinger:"]]
        """,
        encoding="utf-8",
    )
    fights = load_fights(demo_game, path)
    assert [fight.name for fight in fights] == ["Every attack", "Works"]
    assert [fighter.name for fighter in fights[1].fighters] == ["A", "B", "C"]


def test_the_random_fights_are_there_for_any_cards_and_stay_the_same(demo_game: CardsGame):
    fights = [fight for fight in load_fights(demo_game) if fight.name.startswith("Random")]
    assert len(fights) >= 3
    assert any(len(fight.fighters) > 2 for fight in fights)
    assert len({str(fight.fighters) for fight in fights}) == len(fights), "each is another fight"
    again = [fight for fight in load_fights(demo_game) if fight.name.startswith("Random")]
    assert fights == again


def test_random_and_chosen_fighters_can_be_mixed(demo_game: CardsGame, tmp_path: Path):
    path = tmp_path / "fights.toml"
    path.write_text(
        """
        [[fights]]
        name = "Mixed"
        seed = 1
        sides = [["A = random"], ["B = gunslinger:"]]
        """,
        encoding="utf-8",
    )
    _, fight = load_fights(demo_game, path)
    a, b = fight.fighters
    assert (a.name, b.name) == ("A", "B")
    assert a.action_cards
    assert b.character.id == "gunslinger"
    assert not b.action_cards


@pytest.fixture
def lab(demo_game: CardsGame, tmp_path: Path) -> FastAPI:
    return create_lab(
        demo_game,
        [showcase(demo_game)],
        assets_dir=FEATURE,
        override_dir=tmp_path / "assets",
        served_folders={},
    )


@pytest.fixture
async def client(lab: FastAPI) -> AsyncIterator[httpx2.AsyncClient]:
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=lab),
        base_url="http://127.0.0.1",
        headers={"X-Tgame": "1"},
    ) as client:
        yield client


async def test_a_look_is_used_in_the_game_and_found_again(
    client: httpx2.AsyncClient, tmp_path: Path
):
    look = Look(layout="full", melee="swing")
    assert (await client.get("/api/lab")).json()["look"] == Look().model_dump()
    response = await client.put("/api/look", json=look.model_dump())
    assert response.status_code == 200
    file = tmp_path / "assets" / "cards" / "cues" / "duel.html"
    assert Path(response.json()["path"]) == file
    assert file.read_text(encoding="utf-8") == template_of(look)
    assert (await client.get("/api/lab")).json()["look"] == look.model_dump()
    assert (await client.put("/api/look", json=Look().model_dump())).status_code == 200


async def test_a_template_from_elsewhere_is_only_replaced_when_told_to(
    client: httpx2.AsyncClient, tmp_path: Path
):
    file = tmp_path / "assets" / "cards" / "cues" / "duel.html"
    file.parent.mkdir(parents=True)
    file.write_text("mine", encoding="utf-8")
    assert (await client.put("/api/look", json={})).status_code == 409
    assert file.read_text(encoding="utf-8") == "mine"
    response = await client.put("/api/look", params={"replace": True}, json={})
    assert response.status_code == 200
    assert look_of(file.read_text(encoding="utf-8")) == Look()


async def test_a_file_can_be_opened(client: httpx2.AsyncClient):
    look = Look(activation="cards")
    opened = await client.post("/api/open", json={"text": template_of(look)})
    assert opened.json() == look.model_dump()
    assert (await client.post("/api/open", json={"text": "mine"})).status_code == 422


async def test_the_page_gets_the_template_and_the_real_replay(client: httpx2.AsyncClient):
    assert "/lab/lab.js" in (await client.get("/")).text
    for path in ("/lab/lab.js", "/lab/stage.html", "/static/common/template.js"):
        assert (await client.get(path)).status_code == 200
    template = await client.get("/api/template", params={"layout": "full", "scale": 1.2})
    assert template.json()["text"] == template_of(Look(layout="full", scale=1.2))
    assert (await client.get("/api/template", params={"scale": 9})).status_code == 422

    params: dict[str, str | int] = {
        "fight": 0,
        "speed": 2,
        "intro_ms": 700,
        "outro_ms": 0,
        "usual_rate": "card",
        "busy_below_ms": 0,
        "card_ms": 900,
    }
    replay = (await client.get("/api/replay", params=params)).json()
    assert replay["data"]["card_ms"] == 900
    assert replay["duration_ms"] == replay["data"]["end_ms"]
    assert replay["data"]["intro_ms"] == 700
    first = replay["data"]["attacks"][0]
    caption = replay["captions"][0]
    assert first["at_ms"] == 700 + 1500 / 2, "the fight at double speed, the intro not"
    assert caption["at_ms"] < first["at_ms"] < caption["until_ms"]
    assert (await client.get(f"/assets/{first['weapon_image']}")).status_code == 200
    assert (await client.get("/api/replay", params=params | {"fight": 7})).status_code == 404


def test_the_data_version_is_in_the_file():
    """The Simulators page reads it from there (pages/simulators.js)."""
    assert f'<!-- combat-lab {{"data_version": {DATA_VERSION}' in template_of(Look())


@pytest.fixture
def lab_url(lab: FastAPI) -> Iterator[str]:
    """The lab on a free port, in a thread of its own."""
    ports: list[int] = []
    ready, stop = threading.Event(), threading.Event()

    async def serve() -> None:
        async with EmbeddedServer(lab, host="127.0.0.1", port=0, graceful_timeout=1) as server:
            assert server.port is not None
            ports.append(server.port)
            ready.set()
            await asyncio.to_thread(stop.wait)

    thread = threading.Thread(target=lambda: asyncio.run(serve()))
    thread.start()
    assert ready.wait(10)
    yield f"http://127.0.0.1:{ports[0]}/"
    stop.set()
    thread.join(10)


@pytest.fixture
def page() -> Iterator[Page]:
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except PlaywrightError as error:
            if "Executable doesn't exist" in str(error) and not os.environ.get("CI"):
                pytest.skip("run `uv run playwright install chromium` once")
            raise
        yield browser.new_page()
        browser.close()


@pytest.mark.browser
def test_a_look_is_designed_exported_and_opened_again(lab_url: str, page: Page, tmp_path: Path):
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.goto(lab_url)
    duel = page.frame_locator("#stage").locator(".duel")
    expect(duel).to_have_attribute("data-layout", "compact")
    expect(page.locator("#caption")).to_have_text("Shot: miss")  # it plays

    page.get_by_text("Corner", exact=True).click()
    page.get_by_text("Top left").click()
    page.get_by_role("button", name="Components").click()
    page.get_by_text("Loadout row").click()
    page.get_by_role("button", name="Use in game").click()
    expect(page.get_by_text("The next duel uses it")).to_be_visible()
    file = tmp_path / "assets" / "cards" / "cues" / "duel.html"
    look = Look(layout="corner", corner="top-left", activation="loadout")
    assert look_of(file.read_text(encoding="utf-8")) == look

    page.get_by_role("button", name="Standard look").click()
    expect(duel).to_have_attribute("data-layout", "compact")
    page.locator("#file").set_input_files(file)
    expect(duel).to_have_attribute("data-corner", "top-left")
    expect(duel).to_have_attribute("data-activation", "loadout")

    page.get_by_role("button", name="Effects").click()
    page.get_by_text("Stamp", exact=True).click()
    result = page.frame_locator("#stage").locator(".duel-result")
    expect(result).to_have_css("opacity", "1")  # it jumps to the end

    page.get_by_role("button", name=re.compile("Pause|Play")).focus()
    page.keyboard.press("ArrowRight")
    expect(page.locator("#play")).to_have_text("Play")
    assert problems == []
