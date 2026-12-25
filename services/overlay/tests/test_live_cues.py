"""Live cues through the real service: what connected pages receive. How pages draw them is tested
in a browser (``services/manager/tests/test_live_cues_page.py``)."""

import asyncio
import json
import urllib.error
import urllib.request
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import websockets
from pydantic import BaseModel

from tg_contracts import CueClock, LiveCueStarted
from tg_overlay import OverlayService, OverlaySettings
from tg_runtime import (
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    LoadedFeature,
    Supervisor,
)


class NoSettings(BaseModel):
    pass


def noop_setup(ctx: FeatureContext[NoSettings]) -> None:
    pass


@pytest.fixture
def feature(tmp_path: Path) -> LoadedFeature[NoSettings]:
    root = tmp_path / "feature"
    (root / "assets" / "cues").mkdir(parents=True)
    (root / "assets" / "cues" / "fight.js").write_text("export {}", encoding="utf-8")
    (tmp_path / "data" / "demo" / "shared").mkdir(parents=True)
    (tmp_path / "data" / "demo" / "shared" / "evil.js").write_text("evil", encoding="utf-8")
    (root / "defaults.toml").write_text(
        """
        [live_cues.fight]
        script = "cues/fight.js"
        buffer_ms = 700
        [live_cues.lost]
        script = "cues/lost.js"
        [live_cues.evil]
        script = "shared/evil.js"
        """,
        encoding="utf-8",
    )
    definition = FeatureDefinition(
        key="demo",
        root=root,
        settings_model=NoSettings,
        setup=noop_setup,
        served_folders=("shared",),
    )
    return definition.load(ConfigStore(tmp_path / "config", environ={}), data_dir=tmp_path / "data")


class Overlay:
    def __init__(self, bus: InMemoryBus, service: OverlayService, supervisor: Supervisor) -> None:
        self.bus = bus
        self.service = service
        self.supervisor = supervisor

    async def start(self) -> None:
        await self.supervisor.start("overlay")
        await self.service.listening.wait()

    def connect(self) -> websockets.connect:
        return websockets.connect(f"ws://127.0.0.1:{self.service.bound_port}/ws")


async def received(page: websockets.ClientConnection) -> dict[str, Any]:
    return json.loads(await page.recv())


@pytest.fixture
async def overlay(feature: LoadedFeature[NoSettings]) -> AsyncIterator[Overlay]:
    bus = InMemoryBus()
    service = OverlayService(bus, [feature], OverlaySettings(port=0, assets_override_dir=None))
    supervisor = Supervisor(bus)
    supervisor.add(service)
    running = Overlay(bus, service, supervisor)
    async with asyncio.timeout(20):
        await running.start()
        yield running
        await supervisor.stop_all()


async def test_open_pages_get_the_start_every_update_and_the_end(
    overlay: Overlay, feature: LoadedFeature[NoSettings]
):
    ctx = FeatureContext(feature, overlay.bus)
    async with overlay.connect() as page:
        assert await received(page) == {"type": "live_cues", "cues": []}
        cue = await ctx.start_live_cue("fight", health=100)
        await cue.update({"health": 90}, events=[{"hit": 10}], clock=CueClock(time=1.5))
        await cue.end({"winner": "Ann"})
        messages = [await received(page) for _ in range(3)]

    assert messages == [
        {
            "type": "live_start",
            "id": cue.id,
            "cue": "demo.fight",
            "script_url": "/assets/demo/cues/fight.js",
            "assets_url": "/assets/demo",
            "buffer_ms": 700,
            "state": {"health": 100},
            "clock": None,
        },
        {
            "type": "live_update",
            "id": cue.id,
            "changes": {"health": 90},
            "events": [{"hit": 10}],
            "clock": {"time": 1.5, "running": True},
        },
        {"type": "live_end", "id": cue.id, "changes": {"winner": "Ann"}},
    ]


async def test_a_page_that_opens_later_gets_the_current_state(
    overlay: Overlay, feature: LoadedFeature[NoSettings]
):
    ctx = FeatureContext(feature, overlay.bus)
    cue = await ctx.start_live_cue("fight", clock=CueClock(time=0), fighters={"ann": {"health": 9}})
    await cue.update({"fighters": {"ann": {"health": 5}, "bob": {"health": 7}}}, events=[{"x": 1}])
    await asyncio.sleep(0.05)
    async with overlay.connect() as page:
        [shown] = (await received(page))["cues"]
        assert shown["state"] == {"fighters": {"ann": {"health": 5}, "bob": {"health": 7}}}
        assert shown["clock"]["time"] > 0.04, "it ran on since the last message"

    await cue.update(clock=CueClock(time=3, running=False))
    async with overlay.connect() as page:
        [shown] = (await received(page))["cues"]
        assert shown["clock"] == {"time": 3, "running": False}

    await ctx.close()  # the feature stops
    assert cue.ended
    async with overlay.connect() as page:
        assert (await received(page))["cues"] == []


async def test_a_restarted_overlay_asks_for_the_live_cues(
    overlay: Overlay, feature: LoadedFeature[NoSettings]
):
    cue = await FeatureContext(feature, overlay.bus).start_live_cue("fight", round=1)
    await overlay.supervisor.stop("overlay")
    await cue.update({"round": 2})  # nobody listens
    await overlay.start()
    async with overlay.connect() as page:
        message = await received(page)
        if not message["cues"]:  # connected before the answer came
            message = {"cues": [await received(page)]}
        assert [(c["id"], c["state"]) for c in message["cues"]] == [(cue.id, {"round": 2})]


@pytest.mark.parametrize("name", ["demo.lost", "demo.evil", "demo.unknown", "other.fight"])
async def test_a_live_cue_without_a_usable_script_is_not_shown(
    overlay: Overlay, name: str, caplog: pytest.LogCaptureFixture
):
    await overlay.bus.publish(LiveCueStarted(live_cue="1", cue=name))
    async with overlay.connect() as page:
        assert (await received(page))["cues"] == []
    assert name in caplog.text


async def test_scripts_are_served_as_javascript_but_not_from_a_folder_with_other_files(
    overlay: Overlay,
):
    def content_type(path: str) -> str | None:
        url = f"http://127.0.0.1:{overlay.service.bound_port}/assets/{path}"
        with urllib.request.urlopen(url) as response:
            return response.headers["Content-Type"]

    served = await asyncio.to_thread(content_type, "demo/cues/fight.js")
    assert served is not None
    assert served.startswith("text/javascript")
    with pytest.raises(urllib.error.HTTPError, match="404"):
        await asyncio.to_thread(content_type, "demo/shared/evil.js")


async def test_the_countdown_can_be_paused_continued_and_ended(overlay: Overlay):
    countdown = overlay.service.countdown
    async with overlay.connect() as page:
        await received(page)
        await countdown.start(60)
        started = await received(page)
        assert started["cue"] == "overlay.countdown"
        assert started["state"] == {"seconds": 60, "paused": False}
        assert started["clock"]["running"]

        await countdown.resume()  # it runs already: nothing happens
        await countdown.pause()
        await countdown.pause()
        paused = await received(page)
        assert paused["changes"] == {"paused": True}
        assert not paused["clock"]["running"]

        await countdown.resume()
        resumed = await received(page)
        assert resumed["changes"] == {"paused": False}
        assert resumed["clock"]["time"] == pytest.approx(paused["clock"]["time"], abs=0.05)

        await countdown.start(50)  # replaces it
        assert (await received(page))["type"] == "live_end"
        assert (await received(page))["state"]["seconds"] == 50
        await countdown.end()
        assert (await received(page))["type"] == "live_end"
        assert not countdown.shown


async def test_the_countdown_ends_at_zero_but_not_while_paused(overlay: Overlay):
    countdown = overlay.service.countdown
    async with overlay.connect() as page:
        await received(page)
        await countdown.start(0.2)
        await countdown.pause()
        await asyncio.sleep(0.3)
        assert countdown.shown
        await countdown.resume()
        messages = [await received(page) for _ in range(5)]
    assert [m["type"] for m in messages[1:]] == ["live_update"] * 3 + ["live_end"]
    assert messages[3]["clock"] == {"time": 0.2, "running": False}
    assert not countdown.shown
