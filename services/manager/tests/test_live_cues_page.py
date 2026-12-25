"""Live cues on the overlay page, in Chromium: scripts, the clock, reloading, losing the connection.

The overlay service runs alone, with a small feature made here. It is tested in the manager's
folder because the browser fixtures are here (see conftest.py)."""

import asyncio
import re
import threading
from collections.abc import Coroutine, Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Page, expect
from pydantic import BaseModel

from tg_contracts import CueClock, PlayCue
from tg_overlay import OverlayService, OverlaySettings
from tg_runtime import (
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    LiveCue,
    Supervisor,
)

pytestmark = pytest.mark.browser

FIGHT = """
import { html, render } from "/static/common/kit.js";

export function start({ element, state, assets, clock }) {
  const seen = [];
  const draw = (state) => render(html`<p class="fight" data-assets=${assets}>
    ${Object.entries(state.fighters).map(([name, health]) => `${name}:${health}`).join(" ")}
    | ${seen.join(",")} | ${state.winner || "?"}</p>`, element);
  draw(state);
  return {
    update(state, events) {
      if (state.broken) throw new Error("broken on purpose");
      for (const event of events) clock.at(event.t, () => { seen.push(event.name); draw(state); });
      draw(state);
    },
    end(state) { draw(state); return new Promise((resolve) => setTimeout(resolve, 600)); },
  };
}
"""


class NoSettings(BaseModel):
    pass


class Stage:
    """The overlay service in a thread of its own, driven from the test."""

    def __init__(self, root: Path) -> None:
        assets = root / "feature" / "assets" / "cues"
        assets.mkdir(parents=True)
        (assets / "fight.js").write_text(FIGHT, encoding="utf-8")
        (assets / "bad.js").write_text("throw new Error('bad script')", encoding="utf-8")
        (assets / "hi.html").write_text("<b>{{ text }}</b>", encoding="utf-8")
        (root / "feature" / "defaults.toml").write_text(
            """
            [cues.hi]
            template = "cues/hi.html"
            [live_cues.fight]
            script = "cues/fight.js"
            buffer_ms = 200
            [live_cues.bad]
            script = "cues/bad.js"
            """,
            encoding="utf-8",
        )

        def setup(ctx: FeatureContext[NoSettings]) -> None:
            pass

        feature = FeatureDefinition(
            key="demo", root=root / "feature", settings_model=NoSettings, setup=setup
        ).load(ConfigStore(root / "config", environ={}))
        self.override = root / "assets"
        self.bus = InMemoryBus()
        self.ctx = FeatureContext(feature, self.bus)
        self.service = OverlayService(
            self.bus, [feature], OverlaySettings(port=0, assets_override_dir=self.override)
        )
        self.supervisor = Supervisor(self.bus)
        self.supervisor.add(self.service)
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.do(self._start())

    async def _start(self) -> None:
        await self.supervisor.start("overlay")
        await self.service.listening.wait()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.service.bound_port}/"

    def do[T](self, what: Coroutine[Any, Any, T]) -> T:
        return asyncio.run_coroutine_threadsafe(what, self.loop).result(timeout=20)

    def fight(self, **state: Any) -> LiveCue:
        return self.do(self.ctx.start_live_cue("fight", clock=CueClock(time=0), **state))

    def close(self) -> None:
        self.do(self.supervisor.stop_all())
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(20)
        self.loop.close()


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[Stage]:
    running = Stage(tmp_path)
    yield running
    running.close()


def test_a_script_draws_updates_and_removes_its_cue(stage: Stage, page: Page):
    page.goto(stage.url)
    cue = stage.fight(fighters={"Ann": 100, "Boss": 900})
    fight = page.locator(".fight")
    expect(fight).to_have_text(re.compile(r"Ann:100 Boss:900\s*\|\s*\|\s*\?"))
    expect(fight).to_have_attribute("data-assets", "/assets/demo")

    hits = [{"t": 0.0, "name": "first"}, {"t": 0.1, "name": "second"}, {"t": 99, "name": "never"}]
    stage.do(cue.update({"fighters": {"Ann": 80, "Bob": 50}}, events=hits))
    expect(fight).to_have_text(re.compile(r"Ann:80 Boss:900 Bob:50\s*\|\s*first,second\s*\|\s*\?"))

    page.reload()  # as OBS does: the state is there, what happened before is not
    expect(fight).to_have_text(re.compile(r"Ann:80 Boss:900 Bob:50\s*\|\s*\|\s*\?"))

    stage.do(cue.end({"winner": "Boss", "fighters": {"Ann": None}}))
    expect(fight).to_have_text(re.compile(r"Boss:900 Bob:50\s*\|\s*\|\s*Boss"))
    expect(page.locator(".cue")).to_have_count(0)


def test_an_override_replaces_a_script_for_the_next_cue(stage: Stage, page: Page):
    page.goto(stage.url)
    first = stage.fight(fighters={"Ann": 1})
    expect(page.locator(".fight")).to_be_visible()
    stage.do(first.end())
    mine = stage.override / "demo" / "cues" / "fight.js"
    mine.parent.mkdir(parents=True)
    mine.write_text(
        "export function start({ element }) { element.textContent = 'mine'; }", encoding="utf-8"
    )
    second = stage.fight(fighters={"Ann": 1})
    expect(page.get_by_text("mine")).to_be_visible()
    stage.do(second.end())  # a script needn't react to anything
    expect(page.locator(".cue")).to_have_count(0)


def test_a_failing_script_leaves_the_rest_alone(stage: Stage, page: Page):
    errors: list[str] = []
    page.on("console", lambda message: errors.append(message.text))
    page.goto(stage.url)
    stage.do(stage.ctx.start_live_cue("bad"))
    cue = stage.fight(fighters={"Ann": 1})
    fight = page.locator(".fight")
    expect(fight).to_have_text(re.compile("Ann:1"))
    expect(page.locator(".cue")).to_have_count(1)  # the bad one is gone

    stage.do(cue.update({"broken": True}))
    stage.do(cue.update({"broken": None, "fighters": {"Ann": 2}}))
    expect(fight).to_have_text(re.compile("Ann:2"))
    stage.do(stage.bus.publish(PlayCue(cue="demo.hi", data={"text": "still here"})))
    expect(page.get_by_text("still here")).to_be_visible()
    assert any("demo.bad" in error for error in errors)
    assert any("broken on purpose" in error for error in errors)


def test_the_countdown_pauses_survives_a_reload_and_goes_on(stage: Stage, page: Page):
    countdown = stage.service.countdown
    number = page.locator(".overlay-countdown strong")
    page.goto(stage.url)
    stage.do(countdown.start(1000))
    expect(number).to_have_text("1000")
    expect(number).to_have_text("998")

    stage.do(countdown.pause())
    expect(page.locator(".overlay-countdown.paused")).to_be_visible()
    page.wait_for_timeout(700)  # until it caught up with the moment of the pause
    paused_at = number.inner_text()
    page.wait_for_timeout(1200)
    assert number.inner_text() == paused_at

    page.reload()
    expect(page.locator(".overlay-countdown.paused")).to_be_visible()
    expect(number).to_have_text(paused_at)

    stage.do(countdown.resume())
    expect(number).to_have_text(str(int(paused_at) - 1))
    page.reload()
    expect(number).to_have_text(str(int(paused_at) - 2))
    stage.do(countdown.end())
    expect(page.locator(".cue")).to_have_count(0)


def test_live_cues_disappear_when_the_overlay_service_is_gone_for_good(stage: Stage, page: Page):
    page.goto(stage.url)
    stage.fight(fighters={"Ann": 1})
    expect(page.locator(".fight")).to_be_visible()
    stage.do(stage.supervisor.stop("overlay"))
    page.wait_for_timeout(1000)
    expect(page.locator(".fight")).to_be_visible()  # it may be back in a moment
    expect(page.locator(".cue")).to_have_count(0, timeout=8000)


def test_the_clock_follows_the_server_and_never_goes_back(stage: Stage, page: Page):
    page.goto(stage.url)
    shown = page.evaluate(
        """async () => {
          const { CueClock } = await import("/static/common/cue-clock.js");
          let now = 50;
          const clock = new CueClock(0.5, () => now);
          const shown = [clock.time];
          const after = (seconds, time, running) => {
            now += seconds;
            if (time !== undefined) clock.sync({ time, running });
            shown.push(Math.round(clock.time * 1000) / 1000);
          };
          after(0, 10, true);    // starts at the server's time, then waits for the buffer
          after(0.5);
          after(1);
          after(1, 12.4, true);  // 0.1 late: a little slower now, but never back
          after(0.1, 12.6, false);
          after(0.2);
          after(5);              // caught up with the pause, and stays
          after(0, 12.6, true);  // goes on after the buffer
          after(0.5);
          after(1);
          after(0, 100, true);   // a jump
          return shown;
        }"""
    )
    assert shown == [0, 10, 10, 11, 12, 12.1, 12.3, 12.6, 12.6, 12.6, 13.6, 99.5]
