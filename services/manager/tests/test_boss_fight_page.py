"""The live cue of boss fights on the overlay page, in Chromium.

It is tested in the manager's folder because the browser fixtures are here (see conftest.py), and
because the cards feature must not import the overlay service, also not in its tests."""

import asyncio
import re
import shutil
import threading
from collections.abc import Awaitable, Callable, Coroutine, Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi import FastAPI, Request, Response
from playwright.sync_api import Locator, Page, expect

from tg_contracts import ActionTriggered, CueClock, Viewer
from tg_overlay import OverlayService, OverlaySettings
from tg_runtime import (
    Admin,
    ConfigStore,
    FeatureContext,
    InMemoryBus,
    LiveCue,
    Supervisor,
    discover_features,
)

pytestmark = pytest.mark.browser

CONFIG = """
[settings]
collections = ["demo"]
starter_cards = { "demo/pocket_pistol" = 1 }
[settings.boss_fight]
sign_up_seconds = 2
overlay = { outro_ms = 1500 }
"""


class Arena:
    """The cards feature and the overlay service in a thread of their own."""

    def __init__(self, root: Path) -> None:
        cards = discover_features()["cards"]
        assert cards.demo is not None
        assert cards.demo.files is not None
        shutil.copytree(cards.demo.files, root / "data" / "cards")
        (root / "config" / "features").mkdir(parents=True)
        (root / "config" / "features" / "cards.toml").write_text(CONFIG, encoding="utf-8")
        loaded = cards.load(ConfigStore(root / "config", environ={}), data_dir=root / "data")
        self.bus = InMemoryBus()
        self.ctx = FeatureContext(loaded, self.bus, data_dir=root / "data")
        self.definition = cards
        self.service = OverlayService(self.bus, [loaded], OverlaySettings(port=0))
        self.supervisor = Supervisor(self.bus)
        self.supervisor.add(self.service)
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.do(self._start())

    async def _start(self) -> None:
        self.definition.setup(self.ctx)
        await self.ctx.start()
        admin = self.ctx.admin_contribution
        assert admin is not None
        assert admin.router is not None
        app = FastAPI()

        @app.middleware("http")
        async def log_in(  # pyright: ignore[reportUnusedFunction]
            request: Request, call_next: Callable[[Request], Awaitable[Response]]
        ) -> Response:
            request.state.admin = Admin(login="streamer")
            return await call_next(request)

        app.include_router(admin.router)
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
            boss = {"character": "demo/bandit_king", "loadout": {"weapons": ["demo/dynamite"]}}
            setup = {"boss": boss}
            (await client.put("/boss_fight/setup", json=setup)).raise_for_status()
        await self.supervisor.start("overlay")
        await self.service.listening.wait()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.service.bound_port}/"

    def do[T](self, what: Coroutine[Any, Any, T]) -> T:
        return asyncio.run_coroutine_threadsafe(what, self.loop).result(timeout=20)

    def trigger(self, action: str, name: str) -> None:
        event = ActionTriggered(
            action=f"cards.{action}",
            viewer=Viewer(id=name, login=name.lower(), display_name=name),
            source="dev",
        )

        async def handle() -> None:
            await self.ctx.handlers[event.action](event)

        self.do(handle())

    def show(self, fighters: int, detailed: int = 10, allies: int = 0) -> LiveCue:
        """A running fight of F1, F2, ..., without the feature's own logic."""
        state: dict[str, Any] = {
            "phase": "fight",
            "headline": "Fight!",
            "count": f"{fighters} fighters",
            "time": 0,
            "until": 300,
            "boss": {"name": "Boss", "image": "images/character.svg"} | health(900, 900),
            "fighters": {
                f"viewer:{i}": {"name": f"F{i}", "image": "images/character.svg"} | health(100, 100)
                for i in range(1, fighters + 1)
            },
            "allies": {
                f"ally:{i}": {"name": f"A{i}", "image": "images/character.svg"} | health(100, 100)
                for i in range(1, allies + 1)
            },
            "ally_label": "Ally",
            "detailed_fighters": detailed,
            "outro_ms": 500,
        }
        return self.do(self.ctx.start_live_cue("boss_fight", clock=CueClock(time=0), **state))

    async def _close(self) -> None:
        await self.ctx.close()
        await self.supervisor.stop_all()

    def close(self) -> None:
        self.do(self._close())
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(20)
        self.loop.close()


def health(now: float, most: float) -> dict[str, Any]:
    return {"health": now, "max_health": most, "alive": now > 0}


@pytest.fixture
def arena(tmp_path: Path) -> Iterator[Arena]:
    running = Arena(tmp_path)
    yield running
    running.close()


def names(fighters: Locator) -> list[str]:
    return fighters.locator(".name").all_inner_texts()


def test_a_whole_fight_is_shown(arena: Arena, page: Page):
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(arena.url)
    arena.trigger("open_boss_fight", "Streamer")
    headline = page.locator(".boss-fight h1")
    expect(headline).to_contain_text("Join the fight")
    expect(page.locator(".boss-fight .boss .name")).to_have_text("Bandit King")
    expect(page.locator(".boss-fight .timer")).to_have_text(re.compile("0:0[12]"))
    arena.trigger("join_boss_fight", "<b>Ann</b>")
    detailed = page.locator(".detailed .fighter")
    expect(detailed.locator(".name")).to_have_text(["<b>Ann</b>"])  # escaped

    expect(headline).to_have_text("Fight!")
    arena.trigger("join_boss_fight", "Bob")  # late
    expect(detailed.locator(".name")).to_have_text(["<b>Ann</b>", "Bob"])
    expect(page.locator(".number.boss").first).to_be_visible()  # the boss was hit
    expect(page.locator(".effects .used").first).to_have_text("Dynamite", timeout=15_000)
    page.reload()
    expect(detailed.locator(".name")).to_have_text(["<b>Ann</b>", "Bob"])

    expect(headline).to_have_text("Bandit King is defeated!", timeout=20_000)
    expect(page.locator(".boss.dead")).to_be_visible()
    expect(page.locator(".cue")).to_have_count(0)
    assert errors == []


def test_events_change_health_and_who_died_makes_room(arena: Arena, page: Page):
    page.goto(arena.url)
    cue = arena.show(4, detailed=2)
    detailed, compact = page.locator(".detailed .fighter"), page.locator(".compact .fighter")
    expect(detailed.locator(".name")).to_have_text(["F1", "F2"])
    expect(compact.locator(".name")).to_have_text(["F3", "F4"])

    hit = {
        "t": 0.1,
        "type": "attack",
        "by": "boss",
        "fighter": "viewer:1",
        "outcome": "crit",
        "amount": 100,
        "health": 0,
    }
    heal = {"t": 0.1, "type": "heal", "fighter": "viewer:2", "amount": 12, "health": 100}
    arena.do(
        cue.update(
            {"time": 0.2, "fighters": {"viewer:1": health(0, 100)}},
            events=[hit, {"t": 0.1, "type": "died", "fighter": "viewer:1"}, heal],
        )
    )
    expect(page.locator(".number.damage")).to_have_text("-100")
    expect(page.locator(".number.heal")).to_have_text("+12")
    expect(detailed.first).to_have_class("fighter dead")
    expect(detailed.first.locator(".health")).to_have_text("0 / 100")
    # A moment later somebody who still fights gets the place.
    expect(detailed.locator(".name")).to_have_text(["F3", "F2"])
    expect(compact.locator(".name")).to_have_text(["F4", "F1"])
    expect(page.locator(".effects > *")).to_have_count(0)


@pytest.mark.parametrize("fighters", [30, 100])
def test_everybody_fits_on_the_screen(arena: Arena, page: Page, fighters: int):
    page.set_viewport_size({"width": 1920, "height": 1080})
    page.goto(arena.url)
    arena.show(fighters, allies=3)
    expect(page.locator(".fighter")).to_have_count(fighters + 3)
    box = page.locator(".boss-fight").evaluate(
        """box => {
          const { top, left, right, bottom } = box.getBoundingClientRect();
          const smallest = Math.min(...[...box.querySelectorAll(".name")].map(
            (name) => parseFloat(getComputedStyle(name).fontSize)));
          return { inside: top >= 0 && left >= 0 && right <= 1920 && bottom <= 1080,
                   cut: box.scrollHeight > box.clientHeight, smallest };
        }"""
    )
    assert box["inside"]
    assert not box["cut"]
    assert box["smallest"] >= 15.9
    assert len(names(page.locator(".detailed.joined"))) == 10


def test_allies_are_told_apart_and_show_what_happens_to_them(arena: Arena, page: Page):
    page.goto(arena.url)
    cue = arena.show(2, allies=1)
    ally = page.locator(".allies .fighter")
    expect(ally.locator(".name")).to_have_text("Ally A1")
    expect(page.locator(".detailed.joined .name")).to_have_text(["F1", "F2"])
    hit = {"t": 0.1, "type": "attack", "by": "boss", "fighter": "ally:1"}
    hit |= {"outcome": "hit", "amount": 100, "health": 0}
    arena.do(
        cue.update(
            {"time": 0.2, "allies": {"ally:1": health(0, 100)}},
            events=[hit, {"t": 0.1, "type": "died", "fighter": "ally:1"}],
        )
    )
    expect(page.locator(".number.damage")).to_have_text("-100")
    expect(ally).to_have_class("fighter dead")
    page.wait_for_timeout(1500)
    expect(page.locator(".detailed.joined .name")).to_have_text(["F1", "F2"])
