"""The combat lab: the fights to look at, the page's API and what it saves."""

import asyncio
import re
import shutil
import threading
import tomllib
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any, get_args

import httpx2
import pytest
from fastapi import FastAPI
from playwright.sync_api import Page, expect

import tg_feature_cards
from tg_feature_cards import CardsGame, feature
from tg_feature_cards.combat_overlay.look import DuelLook
from tg_feature_cards.demo import FILES
from tg_feature_cards.domain.combat import Attack
from tg_feature_cards.duels.settings import ReplaySettings
from tg_feature_cards.lab.fights import load_fights, showcase
from tg_feature_cards.lab.saving import SettingsFile
from tg_feature_cards.lab.server import create_lab
from tg_runtime import ConfigStore, EmbeddedServer

ROOT = Path(tg_feature_cards.__file__).parent
STYLES = ROOT / "assets/overlays/views/duel"
SAVED = """\
# mine
[settings]
collections = ["demo"]

[settings.duels]
cooldown = 5  # short
"""


def test_every_choice_has_a_style_and_no_style_is_left_over():
    options = {name: get_args(field.annotation) for name, field in DuelLook.model_fields.items()}
    del options["corner"]  # part of the layout
    choices = {f"{name}-{choice}.css" for name, all_ in options.items() for choice in all_}
    assert choices | {"base.css"} == {path.name for path in STYLES.glob("*.css")}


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
    assert [fighter.name for side in fights[1].sides for fighter in side] == ["A", "B", "C"]


def test_the_random_fights_are_there_for_any_cards_and_stay_the_same(demo_game: CardsGame):
    fights = [fight for fight in load_fights(demo_game) if fight.name.startswith("Random")]
    assert len(fights) >= 3
    assert any(len(fight.sides[0]) == len(fight.sides[1]) == 2 for fight in fights)
    assert len({str(fight.sides) for fight in fights}) == len(fights), "each is another fight"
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
    [a], [b] = fight.sides
    assert (a.name, b.name) == ("A", "B")
    assert a.action_cards
    assert b.character.id == "gunslinger"
    assert not b.action_cards


def test_one_fight_has_a_boss(demo_game: CardsGame):
    [fight] = [fight for fight in load_fights(demo_game) if fight.kind == "boss_fight"]
    [boss] = fight.sides[1]
    assert fight.roles == {boss.id: ("boss", None)}
    assert len(fight.sides[0]) > 10
    assert boss.character.stats.max_health == 3000
    assert fight.result.duration > 10, "long enough to look at"


@pytest.fixture
def config(tmp_path: Path) -> Path:
    file = tmp_path / "config" / "features" / "cards.toml"
    file.parent.mkdir(parents=True)
    file.write_text(SAVED, encoding="utf-8")
    return file


@pytest.fixture
def lab(demo_game: CardsGame, tmp_path: Path, config: Path) -> FastAPI:
    store = ConfigStore(tmp_path / "config", environ={})
    return create_lab(
        demo_game,
        [showcase(demo_game), *load_fights(demo_game)[-1:]],
        SettingsFile(store, feature, data_dir=data_with_demo(tmp_path)),
        assets_dir=ROOT / "assets",
        override_dir=tmp_path / "assets",
        served_folders={},
    )


def data_with_demo(root: Path) -> Path:
    shutil.copytree(FILES, root / "data" / "cards")
    return root / "data"


@pytest.fixture
async def client(lab: FastAPI) -> AsyncIterator[httpx2.AsyncClient]:
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=lab),
        base_url="http://127.0.0.1",
        headers={"X-Tgame": "1"},
    ) as client:
        yield client


def chosen(kind: str, view: str, **replay: Any) -> dict[str, Any]:
    return {"kind": kind, "view": view, "replay": replay}


async def test_what_is_chosen_is_saved_in_the_settings(client: httpx2.AsyncClient, config: Path):
    state = (await client.get("/api/lab")).json()
    assert state["replay"] == ReplaySettings().model_dump(mode="json")
    assert state["views"] == ["boss_fight", "duel", "sprites"]
    assert state["used_views"] == {"duel": "duel", "boss_fight": "boss_fight"}

    body = chosen("duel", "duel", speed=2, look={"layout": "full", "melee": "swing"})
    response = await client.put("/api/settings", json=body)
    assert response.status_code == 200
    assert response.json() == {"path": config.as_posix(), "ignored": False}
    text = await asyncio.to_thread(config.read_text, encoding="utf-8")
    assert text.startswith(SAVED), "comments and the rest stay"
    assert tomllib.loads(text)["settings"]["duels"] == {
        "cooldown": 5,
        "replay": {"speed": 2, "look": {"layout": "full", "melee": "swing"}},
    }
    saved = (await client.get("/api/lab")).json()["replay"]
    assert (saved["speed"], saved["look"]["layout"]) == (2, "full")

    assert (await client.put("/api/settings", json=chosen("duel", "duel"))).status_code == 200
    state = (await client.get("/api/lab")).json()
    assert state["replay"] == ReplaySettings().model_dump(mode="json"), "back to the standard"


async def test_a_view_is_saved_for_the_kind_of_fight(
    client: httpx2.AsyncClient, tmp_path: Path, config: Path
):
    views = tmp_path / "assets" / "cards" / "overlays" / "views"
    views.mkdir(parents=True)
    (views / "mine.js").write_text("export const start = () => {};", encoding="utf-8")
    assert "mine" in (await client.get("/api/lab")).json()["views"]
    await client.put("/api/settings", json=chosen("boss_fight", "mine"))
    used = (await client.get("/api/lab")).json()["used_views"]
    assert used == {"duel": "duel", "boss_fight": "mine"}
    response = await client.put("/api/settings", json=chosen("duel", "../mine"))
    assert response.status_code == 422


async def test_it_says_if_something_else_wins_over_the_file(
    client: httpx2.AsyncClient, config: Path
):
    local = config.with_name("cards.local.toml")
    local.write_text("[settings.duels.replay]\nspeed = 3\n", encoding="utf-8")
    response = await client.put("/api/settings", json=chosen("duel", "duel", speed=2))
    assert response.json()["ignored"] is True


async def test_an_exported_look_from_before_is_reported(client: httpx2.AsyncClient, tmp_path: Path):
    assert (await client.get("/api/lab")).json()["old_look"] is None
    file = tmp_path / "assets" / "cards" / "cues" / "duel.html"
    file.parent.mkdir(parents=True)
    file.write_text("old", encoding="utf-8")
    assert (await client.get("/api/lab")).json()["old_look"] == file.as_posix()


async def test_the_page_gets_what_the_overlay_would_get(client: httpx2.AsyncClient):
    assert "/lab/lab.js" in (await client.get("/")).text
    for path in ("/lab/lab.js", "/lab/stage.js", "/lab/stage.html", "/assets/overlays/combat.js"):
        assert (await client.get(path)).status_code == 200

    settings = {"speed": 2, "intro_ms": 700, "outro_ms": 0, "look": {"card_ms": 900}}
    shown: dict[str, Any] = {"fight": 0, "view": "duel", "replay": settings}
    replay = (await client.post("/api/replay", json=shown)).json()
    first = replay["steps"][0]["state"]
    assert (first["view"], first["phase"], first["look"]["card_ms"]) == ("duel", "start", 900)
    assert replay["end"] == replay["over"]
    attack = next(e for step in replay["steps"] for e in step["events"] if e["type"] == "attack")
    caption = replay["captions"][0]
    assert attack["t"] == 0.7 + 1.5 / 2, "the fight at double speed, the intro not"
    assert caption["since"] < attack["t"] < caption["until"]
    weapon = first["fighters"][attack["by"]]["cards"][attack["card"]]
    assert (await client.get(f"/assets/{weapon['image']}")).status_code == 200

    sprites = (await client.post("/api/replay", json=shown | {"view": "sprites"})).json()
    assert "ground_height" in sprites["steps"][0]["state"]["look"], "the settings of that view"

    boss_fight = await client.post("/api/replay", json=shown | {"fight": 1, "view": "boss_fight"})
    state = boss_fight.json()["steps"][0]["state"]
    assert [f["role"] for f in state["fighters"].values()][-1] == "boss"
    assert state["detailed_fighters"] == 10
    assert (await client.post("/api/replay", json=shown | {"fight": 7})).status_code == 404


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


@pytest.mark.browser
def test_a_look_is_chosen_and_saved(lab_url: str, page: Page, config: Path):
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    page.goto(lab_url)
    stage = page.frame_locator("#stage")
    duel = stage.locator(".duel")
    expect(duel).to_have_attribute("data-layout", "compact")
    expect(page.locator("#caption")).to_have_text("Shot: miss")  # it plays

    page.get_by_text("Corner", exact=True).click()
    page.get_by_text("Top left").click()
    page.get_by_role("button", name="Components").click()
    page.get_by_text("Loadout row").click()
    expect(duel).to_have_attribute("data-corner", "top-left")
    expect(duel).to_have_attribute("data-activation", "loadout")
    page.get_by_role("button", name="Use in game").click()
    expect(page.get_by_text("after a restart of the system")).to_be_visible()
    look = tomllib.loads(config.read_text(encoding="utf-8"))["settings"]["duels"]["replay"]["look"]
    assert look == {"layout": "corner", "corner": "top-left", "activation": "loadout"}

    page.get_by_role("button", name="Standard look").click()
    expect(duel).to_have_attribute("data-layout", "compact")

    page.get_by_role("button", name="Effects").click()
    page.get_by_text("Stamp", exact=True).click()
    expect(stage.locator(".duel-result")).to_have_css("opacity", "1")  # it jumps to the end

    page.get_by_role("button", name=re.compile("Pause|Play")).focus()
    page.keyboard.press("ArrowRight")
    expect(page.locator("#play")).to_have_text("Play")

    page.locator("#options").get_by_text("boss_fight", exact=True).click()
    expect(stage.locator(".boss-fight img")).to_have_count(2)  # both in detail
    page.locator("#options").get_by_text("sprites", exact=True).click()
    expect(stage.locator(".sprites .fighter")).to_have_count(2)
    page.get_by_text("As the game does").click()

    page.get_by_text("Boss fight", exact=True).click()
    expect(stage.locator(".boss-fight .boss .name")).to_have_text("Boss")
    page.locator("#options").get_by_text("duel", exact=True).click()
    expect(duel.locator(".duel-fighter")).to_have_count(13)
    assert problems == []


@pytest.mark.browser
def test_a_moment_looks_the_same_however_one_gets_there(lab_url: str, page: Page):
    page.goto(lab_url)
    stage = page.frame_locator("#stage")
    seek = page.get_by_label("Position in the replay")
    health = stage.locator('.duel-fighter[data-side="0"] .duel-health > i')

    expect(health).to_have_count(1)  # it is there

    def jump(seconds: float) -> None:
        seek.evaluate(
            "(e, ms) => { e.value = ms; e.dispatchEvent(new Event('input')); }", seconds * 1000
        )

    jump(7.6)  # a hit at 7.5
    hit = stage.locator('.duel-attack[data-outcome="hit"], .duel-attack[data-outcome="crit"]')
    expect(hit).to_have_count(1)
    expect(health).not_to_have_attribute("style", "width: 100%;")
    width = health.get_attribute("style")
    jump(3)
    expect(health).to_have_attribute("style", "width: 100%;")
    expect(hit).to_have_count(0)
    jump(7.6)
    expect(health).to_have_attribute("style", width or "")
    expect(hit).to_have_count(1)
    page.wait_for_timeout(1500)
    expect(hit).to_have_count(1)  # paused: it stays in the air
