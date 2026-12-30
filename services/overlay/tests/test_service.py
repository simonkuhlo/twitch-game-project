"""Runs the real uvicorn server, so missing server dependencies are caught too."""

import asyncio
import json
import urllib.request
from pathlib import Path

import websockets
from pydantic import BaseModel

from tg_contracts import OverlayPagesChanged, PlayCue, StopCue
from tg_overlay import OverlayService, OverlaySettings
from tg_runtime import (
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    Supervisor,
)


class NoSettings(BaseModel):
    pass


def noop_setup(ctx: FeatureContext[NoSettings]) -> None:
    pass


async def test_cue_reaches_a_connected_page(tmp_path: Path):
    (tmp_path / "defaults.toml").write_text('[cues.hi]\ntemplate = "hi.html"\n', encoding="utf-8")
    definition = FeatureDefinition(
        key="demo", root=tmp_path, settings_model=NoSettings, setup=noop_setup
    )
    feature = definition.load(ConfigStore(tmp_path / "config", environ={}))
    bus = InMemoryBus()
    service = OverlayService(bus, [feature], OverlaySettings(port=0, assets_override_dir=None))
    supervisor = Supervisor(bus)
    supervisor.add(service)
    connected = asyncio.Event()

    async def on_pages(_: OverlayPagesChanged) -> None:
        connected.set()

    bus.subscribe(OverlayPagesChanged, on_pages)
    await supervisor.start_all()
    try:
        await asyncio.wait_for(service.listening.wait(), timeout=30)
        async with websockets.connect(f"ws://127.0.0.1:{service.bound_port}/ws") as page:
            async with asyncio.timeout(30):
                await connected.wait()
                await bus.publish(PlayCue(cue="demo.hi", data={"viewer": "Alice"}))
                await bus.publish(StopCue(cue="demo.hi"))
                message, stop = [json.loads(await page.recv()) for _ in range(2)]
    finally:
        await supervisor.stop_all()

    assert message["template_url"] == "/assets/demo/hi.html"
    assert message["data"] == {"viewer": "Alice"}
    assert stop == {"type": "stop", "cue": "demo.hi"}


async def test_the_test_cue_needs_no_feature_and_open_pages_are_counted(tmp_path: Path):
    bus = InMemoryBus()
    counts: asyncio.Queue[int] = asyncio.Queue()

    async def record(event: OverlayPagesChanged) -> None:
        counts.put_nowait(event.count)

    bus.subscribe(OverlayPagesChanged, record)
    service = OverlayService(bus, [], OverlaySettings(port=0, assets_override_dir=tmp_path))
    supervisor = Supervisor(bus)
    supervisor.add(service)
    await supervisor.start_all()

    def template() -> str:
        url = f"http://127.0.0.1:{service.bound_port}{message['template_url']}"
        with urllib.request.urlopen(url) as response:
            return response.read().decode()

    try:
        async with asyncio.timeout(10):
            await service.listening.wait()
            async with websockets.connect(f"ws://127.0.0.1:{service.bound_port}/ws") as page:
                assert await counts.get() == 1
                await service.play_test_cue()
                message = json.loads(await page.recv())
            assert await counts.get() == 0
        assert message["cue"] == "overlay.test"
        assert message["duration_ms"] == 6000
        assert "It works!" in await asyncio.to_thread(template)

        override = tmp_path / "overlay" / "cues" / "test.html"
        override.parent.mkdir(parents=True)
        override.write_text("mine", encoding="utf-8")
        assert await asyncio.to_thread(template) == "mine"
    finally:
        await supervisor.stop_all()
