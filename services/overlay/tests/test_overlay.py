import asyncio
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import WebSocket
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.websockets import WebSocketDisconnect

from tg_contracts import PlayCue
from tg_overlay.broadcaster import MAX_WAITING, Broadcaster
from tg_overlay.cues import CueMessage, CueResolver
from tg_overlay.live import LiveCues
from tg_overlay.server import create_app
from tg_runtime import (
    AssetResolver,
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    LoadedFeature,
)

LOCAL = "http://127.0.0.1"


class NoSettings(BaseModel):
    pass


def new_broadcaster() -> Broadcaster:
    return Broadcaster(LiveCues().now)


def noop_setup(ctx: FeatureContext[NoSettings]) -> None:
    pass


@pytest.fixture
def feature(tmp_path: Path) -> LoadedFeature[NoSettings]:
    root = tmp_path / "feature"
    (root / "assets" / "cues").mkdir(parents=True)
    (root / "assets" / "cues" / "hello.html").write_text("<p>{{ viewer }}</p>", encoding="utf-8")
    (root / "defaults.toml").write_text(
        '[cues.hello]\ntemplate = "cues/hello.html"\nduration_ms = 1500\n', encoding="utf-8"
    )
    definition = FeatureDefinition(
        key="demo", root=root, settings_model=NoSettings, setup=noop_setup
    )
    return definition.load(ConfigStore(tmp_path / "config", environ={}))


def test_cue_resolves_to_template_url_and_duration(feature: LoadedFeature[Any]):
    message = CueResolver([feature]).resolve(PlayCue(cue="demo.hello", data={"viewer": "A"}))

    assert message == CueMessage(
        cue="demo.hello",
        template_url="/assets/demo/cues/hello.html",
        assets_url="/assets/demo",
        duration_ms=1500,
        data={"viewer": "A"},
    )


def test_duration_from_the_command_wins_over_config(feature: LoadedFeature[Any]):
    message = CueResolver([feature]).resolve(PlayCue(cue="demo.hello", duration_ms=9000))

    assert message is not None
    assert message.duration_ms == 9000


@pytest.mark.parametrize("cue", ["demo.unknown", "other.hello", "nodot"])
def test_unknown_cues_resolve_to_none(feature: LoadedFeature[Any], cue: str):
    assert CueResolver([feature]).resolve(PlayCue(cue=cue)) is None


def test_http_routes(feature: LoadedFeature[Any]):
    client = TestClient(
        create_app(AssetResolver({feature.key: feature.assets_dir}, None), new_broadcaster()),
        base_url=LOCAL,
    )

    assert "overlay.js" in client.get("/").text
    script = client.get("/static/overlay.js")
    assert script.status_code == 200
    assert script.headers["cache-control"] == "no-cache", "updates must reach OBS"
    assert client.get("/assets/demo/cues/hello.html").text == "<p>{{ viewer }}</p>"
    assert client.get("/assets/demo/nope.html").status_code == 404
    assert client.get("/assets/nope/cues/hello.html").status_code == 404


def test_page_loads_the_shared_theme_and_an_optional_streamer_theme(
    feature: LoadedFeature[Any], tmp_path: Path
):
    assets = AssetResolver({feature.key: feature.assets_dir}, None)
    client = TestClient(create_app(assets, new_broadcaster()), base_url=LOCAL)

    page = client.get("/").text
    assert page.index("/static/common/theme.css") < page.index('/theme.css"')
    assert "--tg-panel" in client.get("/static/common/theme.css").text
    assert "/static/common/cues.css" in page
    assert "#stage" in client.get("/static/common/cues.css").text
    assert "renderTemplate" in client.get("/static/common/template.js").text
    css = client.get("/theme.css")
    assert (css.status_code, css.text) == (200, ""), "no theme_css: an empty stylesheet"
    assert css.headers["content-type"].startswith("text/css")

    theme = tmp_path / "theme.css"
    theme.write_text(":root { --tg-panel: red; }", encoding="utf-8")
    themed = TestClient(create_app(assets, new_broadcaster(), theme_css=theme), base_url=LOCAL)
    assert themed.get("/theme.css").text == ":root { --tg-panel: red; }"
    assert themed.get("/theme.css").headers["cache-control"] == "no-store", "edits show at once"
    missing = TestClient(
        create_app(assets, new_broadcaster(), theme_css=tmp_path / "nope.css"), base_url=LOCAL
    )
    assert missing.get("/theme.css").text == ""


def test_websocket_connections_are_tracked(feature: LoadedFeature[Any]):
    broadcaster = new_broadcaster()
    client = TestClient(
        create_app(AssetResolver({feature.key: feature.assets_dir}, None), broadcaster),
        base_url=LOCAL,
    )

    with client.websocket_connect("ws://127.0.0.1/ws"):
        assert broadcaster.connection_count == 1


def test_foreign_hosts_and_origins_are_refused(feature: LoadedFeature[Any]):
    broadcaster = new_broadcaster()
    client = TestClient(
        create_app(AssetResolver({feature.key: feature.assets_dir}, None), broadcaster),
        base_url=LOCAL,
    )

    assert client.get("/", headers={"Host": "evil.example"}).status_code == 400
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("ws://127.0.0.1/ws", headers={"Origin": "http://evil.example"}),
    ):
        pass
    assert broadcaster.connection_count == 0


class FakeSocket:
    """Takes ``takes`` messages, then hangs like a frozen page."""

    def __init__(self, takes: int = 1_000_000) -> None:
        self.takes = takes
        self.sent: list[dict[str, Any]] = []
        self.closed = asyncio.Event()

    async def send_json(self, data: dict[str, Any]) -> None:
        if len(self.sent) == self.takes:
            await asyncio.Event().wait()
        self.sent.append(data)

    async def receive_text(self) -> str:
        await self.closed.wait()
        raise WebSocketDisconnect


async def test_a_hanging_page_is_disconnected_and_holds_up_nobody():
    broadcaster = new_broadcaster()
    good, hanging = FakeSocket(), FakeSocket(takes=1)
    serving = [
        asyncio.create_task(broadcaster.serve(cast(WebSocket, socket)))
        for socket in (good, hanging)
    ]
    message = CueMessage(
        cue="demo.hello", template_url="/t", assets_url="/a", duration_ms=1, data={}
    )
    async with asyncio.timeout(10):
        await asyncio.sleep(0)
        for _ in range(MAX_WAITING + 10):
            broadcaster.send(message)
            await asyncio.sleep(0)
        await serving[1]
        assert broadcaster.connection_count == 1
        good.closed.set()
        await serving[0]

    assert broadcaster.connection_count == 0
    assert good.sent[0] == {"type": "live_cues", "cues": []}
    assert good.sent[1:] == [message.model_dump(mode="json")] * (MAX_WAITING + 10)
