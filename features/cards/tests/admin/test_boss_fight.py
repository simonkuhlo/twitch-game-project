"""The Boss fight page: its API, and the page in a real browser. The fight itself is tested in
``test_boss_fights.py``."""

import random
from collections.abc import Callable, Mapping
from typing import Any, cast

import httpx2
import pytest
from fastapi import APIRouter
from playwright.sync_api import Page, Route, expect

from tg_feature_cards import CardsGame
from tg_feature_cards.admin import admin_router
from tg_feature_cards.bosses.fight import BossFightRefused, BossFights, BossSetupRefused
from tg_feature_cards.bosses.setup import BossSetup
from tg_feature_cards.bosses.status import BossFightStatus
from tg_runtime import FeatureStorage


class FakeFights:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.refuse = False
        self.saved: BossSetup | None = None

    def setup(self) -> tuple[BossSetup | None, list[str]]:
        return self.saved, []

    async def save_setup(self, setup: BossSetup) -> None:
        if self.refuse:
            raise BossSetupRefused(["No.", "Never."])
        self.saved = setup

    def status(self) -> BossFightStatus:
        return BossFightStatus(boss="Survivor", phase="sign_up", places=30)

    def _call(self, name: str) -> None:
        if self.refuse:
            raise BossFightRefused("Not now.")
        self.calls.append(name)

    async def open_now(self) -> None:
        self._call("open")

    def start(self) -> None:
        self._call("start")

    async def pause(self) -> None:
        self._call("pause")

    async def resume(self) -> None:
        self._call("resume")

    def cancel(self) -> None:
        self._call("cancel")


async def test_commands_reach_the_fight(
    settings: CardsGame,
    storage: FeatureStorage,
    serve: Callable[[APIRouter], httpx2.AsyncClient],
):
    fights = FakeFights()
    router = admin_router(settings, storage, random.Random(1), boss_fights=cast(BossFights, fights))
    client = serve(router)
    assert (await client.get("/admin/boss_fight")).json()["phase"] == "sign_up"
    commands = ["open", "start", "pause", "resume", "cancel"]
    for command in commands:
        answer = await client.post(f"/admin/boss_fight/{command}")
        assert answer.json()["boss"] == "Survivor"
    assert fights.calls == commands
    assert (await client.post("/admin/boss_fight/win")).status_code == 422
    fights.refuse = True
    answer = await client.post("/admin/boss_fight/open")
    assert (answer.status_code, answer.json()["detail"]) == (409, "Not now.")


async def test_the_setup_is_saved(
    settings: CardsGame,
    storage: FeatureStorage,
    serve: Callable[[APIRouter], httpx2.AsyncClient],
):
    fights = FakeFights()
    client = serve(
        admin_router(settings, storage, random.Random(1), boss_fights=cast(BossFights, fights))
    )
    url = "/admin/boss_fight/setup"
    assert (await client.get(url)).json() == {"setup": None, "problems": [], "max_allies": 3}
    setup: dict[str, Any] = {
        "boss": {"character": "bandit_king", "loadout": {"weapons": ["longbow"]}},
        "allies": [{"name": " Rex ", "character": "survivor", "loadout": {}}],
    }
    assert (await client.put(url, json=setup)).status_code == 200
    saved = (await client.get(url)).json()["setup"]
    assert saved["boss"] == setup["boss"]
    assert saved["allies"][0]["name"] == "Rex"
    nameless = {**setup, "allies": [{"name": " ", "character": "survivor"}]}
    assert (await client.put(url, json=nameless)).status_code == 422
    fights.refuse = True
    refused = await client.put(url, json=setup)
    assert (refused.status_code, refused.json()["detail"]) == (422, ["No.", "Never."])


class FakeServer:
    """Answers the page like the game would."""

    def __init__(self, page: Page) -> None:
        self.status: dict[str, Any] = BossFightStatus(
            boss="Survivor", phase="none", places=30
        ).model_dump()
        self.answers: Mapping[str, dict[str, Any]] = {}
        self.refusal: str | None = None
        self.saved: dict[str, Any] = {"setup": None, "problems": [], "max_allies": 1}
        self.setups: list[dict[str, Any]] = []
        page.route("**/api/admin/boss_fight**", self._answer)
        page.route("**/api/admin/boss_fight/*", self._answer)
        page.route("**/api/admin/boss_fight/setup", self._answer_setup)

    def _answer_setup(self, route: Route) -> None:
        if route.request.method == "PUT":
            self.setups.append(route.request.post_data_json or {})
        route.fulfill(json=self.saved)

    def _answer(self, route: Route) -> None:
        if route.request.method == "POST":
            if self.refusal is not None:
                route.fulfill(status=409, json={"detail": self.refusal})
                return
            self.status |= self.answers[route.request.url.rpartition("/")[2]]
        route.fulfill(json=self.status)


@pytest.mark.browser
def test_a_fight_is_controlled_from_the_page(url: str, page: Page):
    server = FakeServer(page)
    alice = {
        "id": "1",
        "name": "Alice",
        "character": "Gunslinger",
        "health": None,
        "max_health": None,
    }
    server.answers = {
        "open": {"phase": "sign_up", "seconds_left": 59.2},
        "pause": {"paused": True},
        "resume": {"paused": False},
        "start": {
            "phase": "fight",
            "seconds_left": 300,
            "boss_health": 90,
            "boss_max_health": 100,
            "fighters": [{**alice, "health": 0, "max_health": 100}],
        },
        "cancel": {"phase": "over", "seconds_left": None},
    }
    page.goto(f"{url}/tools/boss_fight")
    pill = page.locator(".pill")
    expect(pill).to_have_text("No boss fight")
    page.get_by_role("button", name="Open sign-up").click()
    expect(pill).to_have_text("Sign-up is open")
    expect(page.locator(".time-left")).to_have_text("1:00")
    start = page.get_by_role("button", name="Start now")
    expect(start).to_be_disabled()
    server.status["fighters"] = [alice]  # noticed without doing anything
    expect(page.locator(".data-table tbody tr")).to_contain_text("Alice")
    ally = {**alice, "id": "ally:1", "name": "Rex"}
    server.status["allies"] = [ally]
    expect(page.locator(".data-table").nth(1)).to_contain_text("Rex")
    server.status["allies"] = []
    expect(page.locator(".data-table")).to_have_count(1)
    page.get_by_role("button", name="Pause").click()
    expect(pill).to_have_text("Sign-up is open (paused)")
    left_scene = page.get_by_text("you left the boss scene")
    expect(left_scene).to_have_count(0)
    server.status["auto_paused"] = True
    expect(left_scene).to_be_visible()
    server.status["auto_paused"] = False
    page.get_by_role("button", name="Continue").click()
    expect(page.get_by_role("button", name="Pause")).to_be_visible()
    start.click()
    expect(page.get_by_text("Boss: 90 / 100")).to_be_visible()
    expect(page.locator(".data-table tbody tr")).to_contain_text("dead")

    page.get_by_role("button", name="Cancel fight").click()
    expect(pill).to_have_text("Over")
    expect(page.locator(".card").first.get_by_role("button")).to_have_count(0)


@pytest.mark.browser
def test_the_page_says_why_something_is_not_possible(url: str, page: Page):
    server = FakeServer(page)
    server.refusal = "There is a boss fight already."
    page.goto(f"{url}/tools/boss_fight")
    page.get_by_role("button", name="Open sign-up").click()
    expect(page.get_by_role("alert")).to_have_text("There is a boss fight already.")


@pytest.mark.browser
def test_a_fight_is_set_up_on_the_page(url: str, page: Page):
    server = FakeServer(page)
    server.answers = {"open": {"phase": "sign_up"}}
    page.goto(f"{url}/tools/boss_fight")
    boss = page.get_by_role("group", name="Boss", exact=True)
    expect(boss.locator("select").first.locator("option")).to_have_text(["Bandit King"])
    expect(page.get_by_text("Not saved yet")).to_be_visible()
    expect(page.get_by_text("the boss does nothing")).to_be_visible()
    page.get_by_role("button", name="Add an ally").click()
    expect(page.get_by_text("1 of 1 allies")).to_be_visible()
    expect(page.get_by_role("button", name="Add an ally")).to_have_count(0)
    name = page.get_by_label("Name", exact=True)
    name.fill("")
    expect(page.get_by_role("button", name="Save")).to_be_disabled()
    name.fill("Rex")
    page.get_by_role("button", name="Open sign-up").click()  # saves it first
    expect(page.locator(".pill")).to_have_text("Sign-up is open")
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    [setup] = server.setups
    assert setup["boss"] == {
        "character": "bandit_king",
        "loadout": {"weapons": [], "passives": []},
    }
    [ally] = setup["allies"]
    assert ally["name"] == "Rex"
    assert ally["loadout"], "a random one to start with"


@pytest.mark.browser
def test_a_setup_that_lost_a_card_can_be_saved_again(url: str, page: Page):
    server = FakeServer(page)
    server.saved |= {
        "setup": {
            "boss": {"character": "bandit_king", "loadout": {"weapons": ["gone", "longbow"]}},
            "allies": [],
        },
        "problems": ["Bandit King: There is no card 'gone'."],
    }
    page.goto(f"{url}/tools/boss_fight")
    expect(page.get_by_role("alert")).to_contain_text("There is no card 'gone'")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_role("alert")).to_have_count(0)
    assert server.setups[0]["boss"]["loadout"]["weapons"] == ["longbow"]
