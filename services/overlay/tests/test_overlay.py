from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import WebSocket
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.websockets import WebSocketDisconnect

from tg_contracts import PlayCue
from tg_overlay.cues import AssetResolver, CueMessage, CueResolver
from tg_overlay.server import Broadcaster, create_app
from tg_runtime import ConfigStore, FeatureContext, FeatureDefinition, LoadedFeature

LOCAL = "http://127.0.0.1"


class NoSettings(BaseModel):
    pass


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
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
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


def test_override_dir_wins_over_feature_assets(feature: LoadedFeature[Any], tmp_path: Path):
    override = tmp_path / "assets"
    (override / "demo" / "cues").mkdir(parents=True)
    (override / "demo" / "cues" / "hello.html").write_text("custom", encoding="utf-8")

    resolved = AssetResolver([feature], override).resolve("demo", "cues/hello.html")

    assert resolved is not None
    assert resolved.read_text(encoding="utf-8") == "custom"


def test_falls_back_to_feature_assets(feature: LoadedFeature[Any], tmp_path: Path):
    resolved = AssetResolver([feature], tmp_path / "empty").resolve("demo", "cues/hello.html")

    assert resolved == feature.assets_dir.resolve() / "cues" / "hello.html"


@pytest.mark.parametrize("path", ["../../secret.txt", "missing.png"])
def test_rejects_traversal_and_missing_files(feature: LoadedFeature[Any], path: str):
    assert AssetResolver([feature], None).resolve("demo", path) is None


def test_http_routes(feature: LoadedFeature[Any]):
    client = TestClient(create_app(AssetResolver([feature], None), Broadcaster()), base_url=LOCAL)

    assert "overlay.js" in client.get("/").text
    script = client.get("/static/overlay.js")
    assert script.status_code == 200
    assert script.headers["cache-control"] == "no-cache", "updates must reach OBS"
    assert client.get("/assets/demo/cues/hello.html").text == "<p>{{ viewer }}</p>"
    assert client.get("/assets/demo/nope.html").status_code == 404
    assert client.get("/assets/nope/cues/hello.html").status_code == 404


def test_websocket_connections_are_tracked(feature: LoadedFeature[Any]):
    broadcaster = Broadcaster()
    client = TestClient(create_app(AssetResolver([feature], None), broadcaster), base_url=LOCAL)

    with client.websocket_connect("ws://127.0.0.1/ws"):
        assert broadcaster.connection_count == 1


def test_foreign_hosts_and_origins_are_refused(feature: LoadedFeature[Any]):
    broadcaster = Broadcaster()
    client = TestClient(create_app(AssetResolver([feature], None), broadcaster), base_url=LOCAL)

    assert client.get("/", headers={"Host": "evil.example"}).status_code == 400
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("ws://127.0.0.1/ws", headers={"Origin": "http://evil.example"}),
    ):
        pass
    assert broadcaster.connection_count == 0


class FakeSocket:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[Any] = []

    async def send_json(self, data: Any) -> None:
        if self.fail:
            raise RuntimeError("gone")
        self.sent.append(data)


async def test_broadcast_sends_to_all_and_drops_broken_sockets():
    broadcaster = Broadcaster()
    good, broken = FakeSocket(), FakeSocket(fail=True)
    broadcaster.add(cast(WebSocket, good))
    broadcaster.add(cast(WebSocket, broken))
    message = CueMessage(
        cue="demo.hello", template_url="/t", assets_url="/a", duration_ms=1, data={}
    )

    await broadcaster.send(message)

    assert good.sent == [message.model_dump(mode="json")]
    assert broadcaster.connection_count == 1
