"""The combat overlay's page in Chromium: a boss fight, a duel, and views of the streamer's own."""

import re
import shutil
from collections.abc import Awaitable, Callable, Coroutine, Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi import FastAPI, Request, Response
from playwright.sync_api import Locator, Page, expect

from tg_contracts import ActionTriggered, OverlayClock, StageChanged, StageShow, Viewer
from tg_feature_cards import feature
from tg_feature_cards.combat_overlay.sprites import SpriteLook
from tg_feature_cards.demo import FILES
from tg_runtime import Admin, ConfigStore, FeatureContext, Overlay, Stages, stages_of
from tg_runtime.testing import ShowOverlay

pytestmark = pytest.mark.browser

CONFIG = """
[settings]
collections = ["demo"]
starter_cards = { "demo/pocket_pistol" = 1 }
[settings.boss_fight]
sign_up_seconds = 2
overlay = { outro_ms = 1500 }
"""

DYNAMITE = '{ type = "damage", amount = 15, target = "enemies" }'
HARMLESS = '{ type = "damage", amount = 1, target = "enemies" }'
BOSS_HEALTH = "max_health = 150"
LESS_HEALTH = "max_health = 100"

BOSS = "fighter:boss:b"


class Arena:
    """The cards feature and the overlay, without the rest of the system."""

    def __init__(self, root: Path, show_overlay: ShowOverlay, config: str = CONFIG) -> None:
        shutil.copytree(FILES, root / "data" / "cards")
        # The boss's dynamite hardly hurts: by chance, it could win a fight the viewers should win.
        # And it has less health: by chance, the fight could take longer than the test waits.
        collection = root / "data" / "cards" / "collections" / "demo" / "collection.toml"
        text = collection.read_text(encoding="utf-8")
        for old, new in ((DYNAMITE, HARMLESS), (BOSS_HEALTH, LESS_HEALTH)):
            assert text.count(old) == 1
            text = text.replace(old, new)
        collection.write_text(text, encoding="utf-8")
        (root / "config" / "features").mkdir(parents=True)
        (root / "config" / "features" / "cards.toml").write_text(config, encoding="utf-8")
        loaded = feature.load(ConfigStore(root / "config", environ={}), data_dir=root / "data")
        self.overlay = show_overlay(loaded)
        bus = self.overlay.bus
        self.stages = Stages(bus, stages_of([loaded]))
        self.ctx = FeatureContext(loaded, bus, data_dir=root / "data", stages=self.stages)
        self.on_stage: list[StageShow | None] = []
        self.do(self._start())

    async def _start(self) -> None:
        async def on_stage(event: StageChanged) -> None:
            self.on_stage.append(event.running)

        self.overlay.bus.subscribe(StageChanged, on_stage)
        feature.setup(self.ctx)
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

    @property
    def url(self) -> str:
        return f"{self.overlay.url}o/cards/combat"

    def do[T](self, what: Coroutine[Any, Any, T]) -> T:
        return self.overlay.loop.do(what)

    def trigger(self, action: str, name: str) -> None:
        event = ActionTriggered(
            action=f"cards.{action}",
            viewer=Viewer(id=name, login=name.lower(), display_name=name),
            source="dev",
        )

        async def handle() -> None:
            await self.ctx.handlers[event.action](event)

        self.do(handle())

    def cancel_show(self) -> None:
        """As the streamer can on the dashboard."""

        async def cancel() -> None:
            running = self.on_stage[-1]
            assert running is not None
            assert self.stages.cancel("main", running.show)

        self.do(cancel())

    def show(self, fighters: int, detailed: int = 10, allies: int = 0, **more: Any) -> Overlay:
        """A running fight of F1, F2, ..., without the feature's own logic."""

        def fighter(name: str, role: str, most: float) -> dict[str, Any]:
            side = int(role == "boss")
            shown = {"name": name, "image": "images/character.svg", "side": side, "role": role}
            return shown | health(most, most)

        everybody = {f"fighter:{i}": fighter(f"F{i}", "fighter", 100) for i in numbers(fighters)}
        for i in numbers(allies):
            everybody[f"fighter:ally:{i}"] = fighter(f"A{i}", "ally", 100) | {"label": "Ally"}
        everybody[BOSS] = fighter("Boss", "boss", 900)
        state: dict[str, Any] = {
            "fight": "1",
            "view": "boss_fight",
            "phase": "fight",
            "headline": "Fight!",
            "count": f"{fighters} fighters",
            "time": 0,
            "until": 300,
            "paused": False,
            "fighters": everybody,
            "detailed_fighters": detailed,
            "fade_ms": 200,
        }
        overlay = self.ctx.overlay("combat")
        self.do(overlay.show(state | more, clock=OverlayClock(time=0)))
        return overlay

    def close(self) -> None:
        self.do(self.ctx.close())


def numbers(amount: int) -> range:
    return range(1, amount + 1)


def health(now: float, most: float) -> dict[str, Any]:
    return {"health": now, "max_health": most, "alive": now > 0}


@pytest.fixture
def arena(tmp_path: Path, show_overlay: ShowOverlay) -> Iterator[Arena]:
    running = Arena(tmp_path, show_overlay)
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
    expect(page.locator(".number.on-boss").first).to_be_visible()  # the boss was hit
    expect(page.locator(".effects .used").first).to_have_text("Dynamite", timeout=15_000)
    page.reload()
    expect(detailed.locator(".name")).to_have_text(["<b>Ann</b>", "Bob"])

    expect(headline).to_have_text("Bandit King is defeated!", timeout=20_000)
    expect(page.locator(".boss.dead")).to_be_visible()
    expect(page.locator(".boss-fight")).to_have_count(0)
    assert errors == []


def test_events_change_health_and_who_died_makes_room(arena: Arena, page: Page):
    page.goto(arena.url)
    overlay = arena.show(4, detailed=2)
    detailed, compact = page.locator(".detailed .fighter"), page.locator(".compact .fighter")
    expect(detailed.locator(".name")).to_have_text(["F1", "F2"])
    expect(compact.locator(".name")).to_have_text(["F3", "F4"])

    hit = {
        "t": 0.1,
        "type": "attack",
        "by": BOSS,
        "fighter": "fighter:1",
        "outcome": "crit",
        "amount": 100,
        "health": 0,
    }
    heal = {"t": 0.1, "type": "heal", "fighter": "fighter:2", "amount": 12, "health": 100}
    arena.do(
        overlay.update(
            {"time": 0.2, "fighters": {"fighter:1": health(0, 100)}},
            events=[hit, {"t": 0.1, "type": "died", "fighter": "fighter:1"}, heal],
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
    overlay = arena.show(2, allies=1)
    ally = page.locator(".allies .fighter")
    expect(ally.locator(".name")).to_have_text("Ally A1")
    expect(page.locator(".detailed.joined .name")).to_have_text(["F1", "F2"])
    hit = {"t": 0.1, "type": "attack", "by": BOSS, "fighter": "fighter:ally:1"}
    hit |= {"outcome": "hit", "amount": 100, "health": 0}
    arena.do(
        overlay.update(
            {"time": 0.2, "fighters": {"fighter:ally:1": health(0, 100)}},
            events=[hit, {"t": 0.1, "type": "died", "fighter": "fighter:ally:1"}],
        )
    )
    expect(page.locator(".number.damage")).to_have_text("-100")
    expect(ally).to_have_class("fighter dead")
    page.wait_for_timeout(1500)
    expect(page.locator(".detailed.joined .name")).to_have_text(["F1", "F2"])


def test_a_paused_fight_stands_still_also_after_a_reload(arena: Arena, page: Page):
    page.goto(arena.url)
    overlay = arena.show(1)
    timer = page.locator(".timer")
    expect(timer).to_have_text("5:00")
    paused = OverlayClock(time=10, running=False)
    arena.do(overlay.update({"time": 10, "paused": True, "headline": "Paused"}, clock=paused))
    for _ in range(2):
        expect(page.locator(".timer.paused")).to_have_text("4:50")
        page.wait_for_timeout(1200)
        assert timer.inner_text() == "4:50"
        page.reload()


DUEL = """
[settings]
collections = ["demo"]
starter_cards = { "demo/pocket_pistol" = 1, "demo/quick_hand" = 1 }
[settings.duels.replay]
max_seconds = 5
outro_ms = 2500
"""


def test_a_whole_duel_is_shown_also_after_a_reload(
    tmp_path: Path, show_overlay: ShowOverlay, page: Page
):
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    arena = Arena(tmp_path, show_overlay, DUEL)
    try:
        page.goto(arena.url)
        arena.trigger("duel", "<b>Ann</b>")
        arena.trigger("accept_duel", "Bob")
        duel = page.locator(".duel")
        expect(duel).to_have_attribute("data-layout", "compact")
        expect(duel.locator(".duel-name")).to_have_text(["<b>Ann</b>", "Bob"])  # escaped
        expect(duel.locator(".duel-action-cards .duel-tile")).to_have_count(2)
        expect(duel.locator(".duel-action .duel-progress").first).to_be_visible()
        expect(duel.locator(".duel-attack").first).to_be_attached()
        page.reload()
        expect(duel.locator(".duel-name")).to_have_text(["<b>Ann</b>", "Bob"])
        # It goes on where it was instead of starting again.
        intro = duel.evaluate("duel => parseFloat(duel.style.getPropertyValue('--begin'))")
        assert intro < -1000
        expect(duel.locator(".duel-result")).to_have_text(re.compile("wins!$|^Draw"), timeout=9000)
        expect(duel.locator('.duel-fighter[data-won="true"]')).to_have_count(1)
        expect(duel).to_have_count(0)
        assert errors == []
    finally:
        arena.close()


def test_a_cancelled_duel_makes_room_for_a_boss_fight(
    tmp_path: Path, show_overlay: ShowOverlay, page: Page
):
    arena = Arena(tmp_path, show_overlay, DUEL)
    try:
        page.goto(arena.url)
        arena.trigger("duel", "Ann")
        arena.trigger("accept_duel", "Bob")
        expect(page.locator(".duel")).to_be_visible()
        arena.trigger("open_boss_fight", "Streamer")
        arena.cancel_show()
        expect(page.locator(".boss-fight")).to_be_visible()
        expect(page.locator(".duel")).to_have_count(0)
    finally:
        arena.close()


SPRITES = CONFIG.replace("outro_ms = 1500", 'outro_ms = 1500, view = "sprites"')


def look(**changes: Any) -> dict[str, Any]:
    return {"view": "sprites", "look": SpriteLook.model_validate(changes).model_dump()}


def feet(page: Page) -> list[tuple[int, int]]:
    """Where everybody is."""
    places: list[list[float]] = page.locator(".sprites .fighter").evaluate_all(
        """all => all.map((one) => {
          const { e, f } = new DOMMatrix(getComputedStyle(one).transform);
          return [e, f];
        })"""
    )
    return [(round(x), round(y)) for x, y in places]


def settled(page: Page) -> tuple[int, int]:
    """Where the last one is, once they stand still on the screen."""
    before = feet(page)[-1]
    for _ in range(50):
        page.wait_for_timeout(300)
        now = feet(page)[-1]
        if now == before and now[0] > 0:
            return now
        before = now
    raise AssertionError(f"still moving at {before}")


def test_a_whole_fight_between_sprites(tmp_path: Path, show_overlay: ShowOverlay, page: Page):
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda m: errors.append(m.text) if m.type in ("error", "warning") else None)
    arena = Arena(tmp_path, show_overlay, SPRITES)
    try:
        page.goto(arena.url)
        arena.trigger("open_boss_fight", "Streamer")
        headline = page.locator(".sprites h1")
        expect(headline).to_contain_text("Join the fight")
        arena.trigger("join_boss_fight", "<b>Ann</b>")
        viewers = page.locator(".sprites .fighter:not(.boss)")
        expect(viewers.locator(".name")).to_have_text(["<b>Ann</b>"])  # escaped
        expect(viewers.locator(".hand")).to_have_count(2)
        expect(viewers.locator(".held")).to_have_attribute("src", re.compile(r"images/sprites/"))
        expect(headline).to_have_text("Fight!")
        arena.trigger("join_boss_fight", "Bob")  # late
        expect(viewers.locator(".name")).to_have_text(["<b>Ann</b>", "Bob"])
        expect(page.locator(".sprites .number").first).to_be_visible()
        expect(page.locator(".effects .used").first).to_have_text("Dynamite", timeout=15_000)
        page.reload()
        expect(viewers.locator(".name")).to_have_text(["<b>Ann</b>", "Bob"])
        expect(headline).to_have_text("Bandit King is defeated!", timeout=20_000)
        expect(page.locator(".fighter.boss.dead .head")).to_be_visible()
        expect(page.locator(".sprites")).to_have_count(0)
        assert errors == []
    finally:
        arena.close()


@pytest.mark.parametrize(("fighters", "wander"), [(1, 2), (30, 1), (100, 1)])
def test_all_sprites_stay_on_the_screen(arena: Arena, page: Page, fighters: int, wander: float):
    page.set_viewport_size({"width": 1920, "height": 1080})
    page.goto(arena.url)
    arena.show(fighters, allies=3, **look(wander=wander))
    expect(page.locator(".sprites .fighter")).to_have_count(fighters + 4)
    for _ in range(3):
        outside = page.locator(".sprites .fighter").evaluate_all(
            """all => all.filter((one) => {
              const label = one.querySelector(".label");
              const { left, right, top, bottom } = label.getBoundingClientRect();
              return left < 0 || top < 0 || right > 1920 || bottom > 1080;
            }).length"""
        )
        assert outside == 0
        page.wait_for_timeout(700)
    smallest = page.locator(".sprites .name").evaluate_all(
        "all => Math.min(...all.map((name) => parseFloat(getComputedStyle(name).fontSize)))"
    )
    assert smallest >= 14


def test_sprites_stroll_and_stop_where_they_are(arena: Arena, page: Page):
    page.set_viewport_size({"width": 1920, "height": 1080})
    page.goto(arena.url)
    overlay = arena.show(5, **look())
    expect(page.locator(".sprites .fighter")).to_have_count(6)
    before = feet(page)
    page.wait_for_timeout(2500)
    assert feet(page) != before
    paused = OverlayClock(time=10, running=False)
    arena.do(overlay.update({"time": 10, "paused": True, "headline": "Paused"}, clock=paused))
    expect(page.locator(".sprites .timer.paused")).to_have_text("4:50")
    page.wait_for_timeout(500)
    there = feet(page)
    page.wait_for_timeout(500)
    assert feet(page) == there
    page.reload()
    expect(page.locator(".sprites .timer.paused")).to_have_text("4:50")
    for (x, y), (old_x, old_y) in zip(feet(page), there, strict=True):
        assert abs(x - old_x) <= 2
        assert abs(y - old_y) <= 2


def test_sprites_act_with_what_they_hold(arena: Arena, page: Page):
    page.set_viewport_size({"width": 1920, "height": 1080})
    page.goto(arena.url)
    sprite = {"hand": "images/sprites/hand.svg", "hat": "images/pack.svg"}
    overlay = arena.show(1, **look(wander=0))
    dressed = {"head": "images/boss.svg", "held": "images/sprites/rifle.svg"} | sprite
    fresh: dict[str, Any] = {
        "name": "New",
        "image": "images/character.svg",
        "side": 0,
        "role": "fighter",
    }
    fresh |= health(100, 100) | {"sprite": dressed}
    arena.do(overlay.update({"time": 0.1, "fighters": {"fighter:2": fresh}}))
    new = page.locator('[data-fighter="fighter:2"]')
    expect(new.locator(".head:not(.card)")).to_have_attribute("src", re.compile("boss.svg"))
    expect(new.locator(".hat")).to_have_attribute("src", re.compile("pack.svg"))
    expect(page.locator('[data-fighter="fighter:1"] .head.card')).to_have_count(1)
    expect(page.locator('[data-fighter="fighter:1"] .held')).to_be_hidden()  # nothing to hold
    home = settled(page)  # they walk in from outside
    strike = {"t": 5, "type": "attack", "by": "fighter:2", "fighter": BOSS, "outcome": "hit"}
    strike |= {"weapon_type": "melee", "held": "images/sprites/blade.svg"}
    strike |= {"amount": 100, "health": 800}
    # The clock stops at the hit: there is no moment to miss, however slow the computer is.
    hit = OverlayClock(time=5, running=False)
    arena.do(overlay.update({"time": 5}, events=[strike], clock=hit))
    expect(new.locator(".held")).to_have_attribute("src", re.compile("blade.svg"))
    expect(page.locator(".sprites .number.damage")).to_have_text("-100")
    assert settled(page)[0] > home[0] + 200, "they are at the boss"
    arena.do(overlay.update({"time": 5.1}, clock=OverlayClock(time=5)))
    page.wait_for_timeout(1000)
    assert settled(page) == home, "and back"


def test_one_fight_leaves_and_the_next_one_comes(arena: Arena, page: Page):
    page.goto(arena.url)
    overlay = arena.show(1)
    expect(page.locator(".detailed .name")).to_have_text(["F1"])
    arena.do(overlay.clear())
    expect(page.locator(".boss-fight")).to_have_count(0)
    arena.show(2, fight="2")
    expect(page.locator(".detailed .name")).to_have_text(["F1", "F2"])


def test_a_view_of_your_own_is_a_file_and_a_setting(
    tmp_path: Path, show_overlay: ShowOverlay, page: Page, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.chdir(tmp_path)  # assets/ is next to the config
    views = tmp_path / "assets" / "cards" / "overlays" / "views"
    views.mkdir(parents=True)
    (views / "mine.js").write_text(MY_VIEW, encoding="utf-8")
    config = CONFIG.replace("outro_ms = 1500", 'view = "mine", outro_ms = 1500, fade_ms = 0')
    arena = Arena(tmp_path, show_overlay, config)
    try:
        page.goto(arena.url)
        arena.trigger("open_boss_fight", "Streamer")
        mine = page.locator(".mine")
        expect(mine).to_have_text(re.compile("^sign_up: Bandit King"))
        arena.trigger("join_boss_fight", "Ann")
        expect(mine).to_have_text(re.compile("^fight: Ann, Bandit King.*attack"))
        arena.cancel_show()
        expect(mine).to_have_count(0)
    finally:
        arena.close()


MY_VIEW = """
export function start({ element, fight }) {
  const box = document.createElement("p");
  box.className = "mine";
  element.append(box);
  const seen = new Set();
  const draw = ({ phase, fighters }) => {
    const names = Object.values(fighters).map((fighter) => fighter.name).sort();
    box.textContent = `${phase}: ${names.join(", ")} ${[...seen].join(" ")}`;
  };
  draw(fight);
  return { show: draw, happen(event, now) { seen.add(event.type); draw(now); } };
}
"""
