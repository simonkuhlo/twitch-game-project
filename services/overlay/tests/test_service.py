"""Runs the real uvicorn server, so missing server dependencies are caught too."""

import asyncio
import json
from pathlib import Path

import websockets
from pydantic import BaseModel

from tg_contracts import PlayCue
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
    await supervisor.start_all()
    try:
        await asyncio.wait_for(service.listening.wait(), timeout=2)
        async with websockets.connect(f"ws://127.0.0.1:{service.bound_port}/ws") as page:
            await asyncio.sleep(0.05)  # let the server register the connection
            await bus.publish(PlayCue(cue="demo.hi", data={"viewer": "Alice"}))
            message = json.loads(await asyncio.wait_for(page.recv(), timeout=2))
    finally:
        await supervisor.stop_all()

    assert message["template_url"] == "/assets/demo/hi.html"
    assert message["data"] == {"viewer": "Alice"}
