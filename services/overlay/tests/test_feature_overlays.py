"""Feature overlays through the real service: what their pages receive. What the pages do with it is
tested in a browser (``services/manager/tests/test_feature_overlays_page.py``)."""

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

from tg_contracts import OverlayClock, OverlayPagesChanged, OverlayUpdated, StageChanged
from tg_overlay import DEMO_OVERLAY, Demo, OverlayService, OverlaySettings
from tg_runtime import (
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    LoadedFeature,
    Stages,
    Supervisor,
)


class NoSettings(BaseModel):
    pass


def noop_setup(ctx: FeatureContext[NoSettings]) -> None:
    pass


class Running:
    def __init__(self, feature: LoadedFeature[NoSettings]) -> None:
        self.bus = InMemoryBus()
        self.ctx = FeatureContext(feature, self.bus)
        self.service = OverlayService(
            self.bus, [feature], OverlaySettings(port=0, assets_override_dir=None)
        )
        self.supervisor = Supervisor(self.bus)
        self.supervisor.add(self.service)

    async def start(self) -> None:
        await self.supervisor.start("overlay")
        await self.service.listening.wait()

    def connect(self, path: str = "demo/fight") -> websockets.connect:
        return websockets.connect(f"ws://127.0.0.1:{self.service.bound_port}/ws/{path}")

    def status(self, path: str) -> int:
        url = f"http://127.0.0.1:{self.service.bound_port}{path}"
        try:
            with urllib.request.urlopen(url) as response:
                return response.status
        except urllib.error.HTTPError as error:
            return error.code


async def received(page: websockets.ClientConnection) -> dict[str, Any]:
    return json.loads(await page.recv())


@pytest.fixture
async def running(tmp_path: Path) -> AsyncIterator[Running]:
    root = tmp_path / "feature"
    (root / "assets").mkdir(parents=True)
    (root / "assets" / "fight.js").write_text("export {}", encoding="utf-8")
    (root / "defaults.toml").write_text(
        """
        [overlays.fight]
        script = "fight.js"
        buffer_ms = 700
        [overlays.shop]
        script = "gone.js"
        title = "The shop"
        """,
        encoding="utf-8",
    )
    definition = FeatureDefinition(
        key="demo", root=root, settings_model=NoSettings, setup=noop_setup
    )
    running = Running(definition.load(ConfigStore(tmp_path / "config", environ={})))
    async with asyncio.timeout(20):
        await running.start()
        yield running
        await running.supervisor.stop_all()


async def test_each_overlay_has_a_page_with_its_own_messages(running: Running):
    async with running.connect() as fight, running.connect("demo/shop") as shop:
        assert (await received(fight))["state"] == {}
        assert (await received(shop))["script_url"] == "/assets/demo/gone.js"
        overlay = running.ctx.overlay("fight")
        await overlay.show({"health": 9}, clock=OverlayClock(time=0))
        await overlay.update({"health": 5}, events=[{"hit": 4}])
        shown, changed = await received(fight), await received(fight)
        assert shown["type"] == "overlay"
        assert shown["state"] == {"health": 9}
        assert shown["buffer_ms"] == 700
        assert shown["clock"]["running"]
        assert changed == {
            "type": "update",
            "changes": {"health": 5},
            "events": [{"hit": 4}],
            "clock": None,
        }
        await running.ctx.overlay("shop").show({"open": True})
        assert (await received(shop))["state"] == {"open": True}, "nothing of the fight"


async def test_a_later_page_and_a_restarted_service_have_the_current_state(running: Running):
    overlay = running.ctx.overlay("fight")
    await overlay.show({"health": 9})
    await overlay.update({"health": 5})
    async with running.connect() as page:
        assert (await received(page))["state"] == {"health": 5}

    await running.supervisor.stop("overlay")
    await overlay.update({"health": 1})  # nobody listens
    await running.start()
    async with running.connect() as page:
        message = await received(page)
        if not message["state"]:  # connected before the answer came
            message = await received(page)
        assert message["state"] == {"health": 1}


async def test_an_update_of_something_unknown_is_ignored(running: Running):
    await running.ctx.overlay("fight").show({"health": 9})
    for key in ("demo.fight", "demo.nope"):
        await running.bus.publish(OverlayUpdated(overlay=key, run="old", changes={"health": 1}))
    async with running.connect() as page:
        assert (await received(page))["state"] == {"health": 9}


async def test_addresses_and_missing_scripts(running: Running, caplog: pytest.LogCaptureFixture):
    paths = ("/o/demo/fight", "/o/overlay/demo", "/o/demo/nope")
    found = [await asyncio.to_thread(running.status, path) for path in paths]
    assert found == [200, 200, 404]

    def script_type() -> str | None:
        url = f"http://127.0.0.1:{running.service.bound_port}/assets/demo/fight.js"
        with urllib.request.urlopen(url) as response:
            return response.headers["Content-Type"]

    served = await asyncio.to_thread(script_type)
    assert served is not None
    assert served.startswith("text/javascript"), "browsers run nothing else as a module"
    with pytest.raises(websockets.InvalidStatus):
        await running.connect("demo/nope")
    await running.supervisor.stop("overlay")
    caplog.clear()
    await running.start()
    assert "The script gone.js of the overlay demo.shop is missing" in caplog.text
    assert "fight.js" not in caplog.text
    listed = running.service.feature_overlays()
    assert [(o.key, o.title) for o in listed] == [
        ("demo.fight", "demo: fight"),
        ("demo.shop", "The shop"),
    ]


async def test_pages_are_counted_per_overlay(running: Running):
    counts: asyncio.Queue[tuple[str | None, int]] = asyncio.Queue()

    async def record(event: OverlayPagesChanged) -> None:
        counts.put_nowait((event.overlay, event.count))

    running.bus.subscribe(OverlayPagesChanged, record)
    async with running.connect():
        assert await counts.get() == ("demo.fight", 1)
    assert await counts.get() == ("demo.fight", 0)


async def test_the_other_overlays_are_told_when_the_stage_is_taken(
    running: Running, caplog: pytest.LogCaptureFixture
):
    async with running.connect("demo/shop") as shop:
        assert not (await received(shop))["stage_taken"]
        async with running.ctx.stage("fight", "A duel"):
            assert await received(shop) == {"type": "stage", "taken": True}
            async with running.connect() as fight, running.connect("demo/shop") as later:
                assert not (await received(fight))["stage_taken"], "it is its own show"
                assert (await received(later))["stage_taken"]
        assert await received(shop) == {"type": "stage", "taken": False}
        assert "'A duel' started, but no page of the overlay demo.fight is open" in caplog.text
        caplog.clear()
        async with running.ctx.stage("shop", "A sale"):
            await asyncio.sleep(0.05)
        assert "A sale" not in caplog.text


async def test_the_demo_takes_turns_pauses_and_can_be_ended(
    running: Running, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr("tg_overlay.demo.LEAVES_S", 0)
    stages = Stages(running.bus, {DEMO_OVERLAY: "main"})
    demo = Demo(running.bus, stages, DEMO_OVERLAY)
    seen: list[StageChanged] = []

    async def record(event: StageChanged) -> None:
        seen.append(event)

    running.bus.subscribe(StageChanged, record)
    async with running.connect("overlay/demo") as page:
        assert (await received(page))["state"] == {}
        await demo.pause()  # nothing is shown: nothing happens
        demo.start(60)
        demo.start(0.1)
        shown = await received(page)
        assert shown["state"] == {"title": "Demo 1", "seconds": 60, "paused": False}
        await demo.pause()
        paused = await received(page)
        assert paused["changes"] == {"paused": True}
        assert not paused["clock"]["running"]
        await demo.resume()
        assert (await received(page))["clock"]["running"]
        assert demo.shown

        demo.end()
        assert (await received(page))["state"] == {}
        assert (await received(page))["state"]["title"] == "Demo 2"
        assert (await received(page))["state"] == {}, "ends at zero by itself"

        demo.start(60)
        assert (await received(page))["state"]["title"] == "Demo 3"
        await stages.settled()
        running_now = seen[-1].running
        assert running_now is not None
        stages.cancel("main", running_now.show)
        assert (await received(page))["state"] == {}
        assert not demo.shown
