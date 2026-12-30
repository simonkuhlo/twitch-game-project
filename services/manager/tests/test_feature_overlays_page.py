"""Feature overlay pages in Chromium: the script, its clock, reloading, losing the connection, and
the building blocks for scripts."""

import asyncio
import re
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Page, expect
from pydantic import BaseModel

from tg_contracts import OverlayClock, OverlayPagesChanged
from tg_overlay import DEMO_OVERLAY, Demo, OverlayService, OverlaySettings
from tg_runtime import (
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    Stages,
    Stopwatch,
    Supervisor,
)
from tg_runtime.testing import BackgroundLoop

pytestmark = pytest.mark.browser

FIGHT = """
window.starts = (window.starts || 0) + 1;

export function start({ element, state, assets, clock }) {
  const seen = [];
  let taken = false;
  const draw = (next) => {
    state = next;
    if (state.broken) throw new Error("broken on purpose");
    element.dataset.assets = assets;
    element.textContent = state.name ? `${state.name} | ${seen.join(",")} | ${taken}` : "";
  };
  draw(state);
  clock.watch((time) => { element.dataset.time = time; });
  return {
    update(next, events) {
      for (const event of events) clock.at(event.t, () => { seen.push(event.name); draw(state); });
      draw(next);
    },
    stage(now) { taken = now; draw(state); },
  };
}
"""


class NoSettings(BaseModel):
    pass


class Running:
    """The overlay service in a thread of its own, with a small feature."""

    def __init__(self, root: Path) -> None:
        assets = root / "feature" / "assets"
        assets.mkdir(parents=True)
        (assets / "fight.js").write_text(FIGHT, encoding="utf-8")
        for cue in ("hi", "ho"):
            (assets / f"{cue}.html").write_text(cue, encoding="utf-8")
        (root / "feature" / "defaults.toml").write_text(
            """
            [cues.hi]
            template = "hi.html"
            [cues.ho]
            template = "ho.html"
            [overlays.fight]
            script = "fight.js"
            buffer_ms = 200
            [overlays.other]
            script = "fight.js"
            """,
            encoding="utf-8",
        )

        def setup(ctx: FeatureContext[NoSettings]) -> None:
            pass

        feature = FeatureDefinition(
            key="demo", root=root / "feature", settings_model=NoSettings, setup=setup
        ).load(ConfigStore(root / "config", environ={}))
        self.bus = InMemoryBus()
        self.stages = Stages(
            self.bus, {"demo.fight": "main", "demo.other": "main", DEMO_OVERLAY: "main"}
        )
        self.ctx = FeatureContext(feature, self.bus, stages=self.stages)
        self.overlay = self.ctx.overlay("fight")
        self.demo = Demo(self.bus, self.stages, DEMO_OVERLAY)
        self.service = OverlayService(self.bus, [feature], OverlaySettings(port=0))
        self.supervisor = Supervisor(self.bus)
        self.supervisor.add(self.service)
        self.loop = BackgroundLoop()
        self.do = self.loop.do
        self.do(self._start())

    async def _start(self) -> None:
        await self.supervisor.start("overlay")
        await self.service.listening.wait()

    def url(self, path: str = "demo/fight") -> str:
        return f"http://127.0.0.1:{self.service.bound_port}/o/{path}"

    def show(self, **state: Any) -> None:
        self.do(self.overlay.show(state, clock=OverlayClock(time=0)))

    def close(self) -> None:
        async def stop() -> None:
            self.stages.close()
            await self.supervisor.stop_all()

        self.do(stop())
        self.loop.close()


@pytest.fixture
def running(tmp_path: Path) -> Iterator[Running]:
    started = Running(tmp_path)
    yield started
    started.close()


def test_the_script_stays_and_draws_what_comes(running: Running, page: Page):
    page.goto(running.url())
    overlay = page.locator("#overlay")
    expect(overlay).to_have_attribute("data-assets", "/assets/demo")
    expect(overlay).to_have_text("")
    running.show(name="Ann")
    expect(overlay).to_have_text("Ann |  | false")
    hits = [{"t": 0, "name": "first"}, {"t": 0.1, "name": "second"}, {"t": 99, "name": "never"}]
    running.do(running.overlay.update({"name": "Bob"}, events=hits))
    expect(overlay).to_have_text("Bob | first,second | false")

    running.show(name="Cy")  # the script is still the same, but the clock begins again
    expect(overlay).to_have_text("Cy | first,second | false")
    assert float(overlay.get_attribute("data-time") or 99) < 5
    assert page.evaluate("window.starts") == 1

    page.reload()  # as OBS does: the state is there, what happened before is not
    expect(overlay).to_have_text("Cy |  | false")
    running.do(running.overlay.clear())
    expect(overlay).to_have_text("")


def test_the_last_moments_are_shown_before_something_new(running: Running, page: Page):
    page.goto(running.url())
    overlay = page.locator("#overlay")
    watch = Stopwatch()
    running.show(name="Ann")
    expect(overlay).to_have_text(re.compile("Ann"))
    running.do(running.overlay.update({}, events=[{"t": watch.time, "name": "last"}]))
    running.show(name="Bob")
    expect(overlay).to_have_text("Bob | last | false")


def test_it_learns_that_the_stage_is_taken(running: Running, page: Page):
    page.goto(running.url())
    overlay = page.locator("#overlay")
    running.show(name="Ann")

    async def other_show() -> None:
        async with running.ctx.stage("other", "Something else"):
            await asyncio.sleep(1)

    expect(overlay).to_have_text("Ann |  | false")
    show = asyncio.run_coroutine_threadsafe(other_show(), running.loop._loop)  # pyright: ignore[reportPrivateUsage]
    expect(overlay).to_have_text("Ann |  | true")
    show.result(20)
    expect(overlay).to_have_text("Ann |  | false")


def test_a_failing_update_does_not_stop_the_next_one(running: Running, page: Page):
    errors: list[str] = []
    page.on("console", lambda message: errors.append(message.text))
    page.goto(running.url())
    running.show(name="Ann", broken=True)
    running.do(running.overlay.update({"broken": None}))
    expect(page.locator("#overlay")).to_have_text("Ann |  | false")
    assert any("/o/demo/fight" in e and "broken on purpose" in e for e in errors)


def test_nothing_outdated_stays_without_a_connection(running: Running, page: Page):
    page.goto(running.url())
    overlay = page.locator("#overlay")
    running.show(name="Ann")
    expect(overlay).to_have_text("Ann |  | false")
    running.do(running.supervisor.stop("overlay"))
    page.wait_for_timeout(1000)
    expect(overlay).to_have_text("Ann |  | false")  # it may be back in a moment
    expect(overlay).to_have_text("", timeout=8000)


def test_the_demo_shows_one_countdown_after_the_other(running: Running, page: Page):
    page.goto(running.url("overlay/demo"))
    demo, title = running.demo, page.locator(".demo b")

    async def start(seconds: float) -> None:
        demo.start(seconds)

    async def end() -> None:
        demo.end()

    running.do(start(1000))
    running.do(start(500))
    expect(title).to_have_text("Demo 1")
    number = page.locator(".demo strong")
    expect(number).to_have_text("998")
    running.do(demo.pause())
    expect(page.locator(".demo.paused")).to_be_visible()
    page.wait_for_timeout(500)
    paused_at = number.inner_text()
    page.reload()
    expect(number).to_have_text(paused_at)
    running.do(end())
    expect(title).to_have_text("Demo 2")
    running.do(end())
    expect(title).to_have_count(0)


def test_the_building_blocks_for_scripts(running: Running, page: Page):
    page.set_viewport_size({"width": 960, "height": 1080})
    page.goto(running.url())
    found = page.evaluate(
        """async () => {
          const { Effects, fadeOut, fitScreen, preload } = await import(
            "/static/common/overlay.js");
          const root = document.createElement("div");
          root.style.cssText = "position: absolute; inset: 0";
          document.body.append(root);
          const screen = fitScreen(root);
          const box = document.createElement("div");
          box.style.cssText =
            "position: absolute; left: 100px; top: 200px; width: 50px; height: 20px";
          const layer = document.createElement("div");
          layer.style.cssText = "position: absolute; inset: 0";
          screen.append(box, layer);
          const { left, top, width, height } = screen.getBoundingClientRect();

          const clock = { time: 10 };
          const effects = new Effects(layer, { clock });
          const place = effects.place(box);
          const number = effects.float("number", place, { text: "-5", at: 9.5, duration: 50 });
          const shot = effects.fly("shot", place, { x: 500, y: 500 }, { duration: 50 });
          const shown = layer.children.length;
          const late = effects.play("late", [{ opacity: 1 }], { at: 8 });
          await new Promise((resolve) => setTimeout(resolve, 400));
          const left_over = layer.children.length;
          effects.play("long", [{ opacity: 1 }], { duration: 60000 });
          effects.clear();
          await fadeOut(box, 10);
          const pixel = "data:image/gif;base64," +
            "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
          await preload([pixel, pixel, "/assets/demo/gone.png"]);
          return {
            screen: [left, top, width, height], place, text: number.textContent, shown, late,
            left_over, cleared: layer.children.length, faded: !box.isConnected,
          };
        }"""
    )
    assert found == {
        "screen": [0, 270, 960, 540],
        "place": {"x": 125, "y": 210, "width": 50, "height": 20},
        "text": "-5",
        "shown": 2,
        "late": None,
        "left_over": 0,
        "cleared": 0,
        "faded": True,
    }
    page.set_viewport_size({"width": 1920, "height": 1080})
    expect(page.locator("body > div > div").last).to_have_css(
        "transform", "matrix(1, 0, 0, 1, -960, -540)"
    )


def test_the_clock_follows_the_server_and_never_goes_back(running: Running, page: Page):
    page.goto(running.url())
    shown = page.evaluate(
        """async () => {
          const { OverlayClock } = await import("/static/common/overlay-clock.js");
          let now = 50;
          const clock = new OverlayClock(0.5, () => now);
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


def test_a_cue_can_be_stopped(running: Running, page: Page):
    connected = threading.Event()

    async def on_pages(_: OverlayPagesChanged) -> None:
        connected.set()

    running.bus.subscribe(OverlayPagesChanged, on_pages)
    page.goto(f"http://127.0.0.1:{running.service.bound_port}/")
    assert connected.wait(20)
    running.do(running.ctx.play_cue("hi", duration_ms=60_000))
    running.do(running.ctx.play_cue("ho", duration_ms=60_000))
    expect(page.locator(".cue")).to_have_text(["hi", "ho"])
    running.do(running.ctx.stop_cue("hi"))
    expect(page.locator(".cue")).to_have_text(["ho"])
