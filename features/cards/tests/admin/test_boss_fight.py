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
from tg_feature_cards.bosses.fight import BossFightRefused, BossFights
from tg_feature_cards.bosses.status import BossFightStatus
from tg_runtime import FeatureStorage


class FakeFights:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.refuse = False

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


class FakeServer:
    """Answers the page like the game would."""

    def __init__(self, page: Page) -> None:
        self.status: dict[str, Any] = BossFightStatus(
            boss="Survivor", phase="none", places=30
        ).model_dump()
        self.answers: Mapping[str, dict[str, Any]] = {}
        self.refusal: str | None = None
        page.route("**/api/admin/boss_fight**", self._answer)
        page.route("**/api/admin/boss_fight/*", self._answer)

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
    page.get_by_role("button", name="Pause").click()
    expect(pill).to_have_text("Sign-up is open (paused)")
    page.get_by_role("button", name="Continue").click()
    expect(page.get_by_role("button", name="Pause")).to_be_visible()
    start.click()
    expect(page.get_by_text("Boss: 90 / 100")).to_be_visible()
    expect(page.locator(".data-table tbody tr")).to_contain_text("dead")

    page.get_by_role("button", name="Cancel fight").click()
    expect(pill).to_have_text("Over")
    expect(page.get_by_role("button")).to_have_count(0)


@pytest.mark.browser
def test_the_page_says_why_something_is_not_possible(url: str, page: Page):
    server = FakeServer(page)
    server.refusal = "There is a boss fight already."
    page.goto(f"{url}/tools/boss_fight")
    page.get_by_role("button", name="Open sign-up").click()
    expect(page.get_by_role("alert")).to_have_text("There is a boss fight already.")
    server.status["boss"] = None
    expect(page.get_by_text("No boss is set")).to_be_visible()
    expect(page.get_by_role("button", name="Open sign-up")).to_be_disabled()
