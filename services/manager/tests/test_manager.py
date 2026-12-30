"""The manager core, and its web API against the real uvicorn server."""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import httpx2
import pytest
import websockets
from pydantic import TypeAdapter
from websockets.exceptions import InvalidStatus

from tg_contracts import (
    ChannelPointTrigger,
    ChatCommandTrigger,
    ConnectionStateChanged,
    Event,
    FeatureSettingsReported,
    FeatureSettingsRequested,
    FeatureSettingsSaved,
    OperatorPromptCleared,
    OperatorPromptRaised,
    SaveFeatureSettings,
    SaveFeatureTriggers,
    SceneChanged,
)
from tg_manager.api import (
    ConnectionInfo,
    History,
    MessageEntry,
    ScenarioInfo,
    StateSnapshot,
    UiMessage,
)
from tg_manager.manager import Manager, ManagerSettings
from tg_manager.web import WebServer
from tg_runtime import request


def write_config(path: Path) -> Path:
    path.mkdir()
    data = (path.parent / "data").as_posix()  # never the repository's data/ folder
    (path / "app.toml").write_text(
        f'[features]\nenabled = ["toys"]\n[storage]\ndata_dir = "{data}"\n', encoding="utf-8"
    )
    (path / "overlay.toml").write_text("port = 0\n", encoding="utf-8")  # any free port
    (path / "web.toml").write_text("port = 0\n", encoding="utf-8")
    (path / "obs.toml").write_text("enabled = false\n", encoding="utf-8")
    (path / "scenarios.toml").write_text(
        'fallback = "all"\n[scenarios.all]\nactions = ["*"]\n', encoding="utf-8"
    )
    return path


@pytest.fixture
def config(tmp_path: Path) -> Path:
    return write_config(tmp_path / "config")


@pytest.fixture
async def manager(config: Path) -> AsyncGenerator[Manager]:
    manager = Manager(config, ManagerSettings(port=0), environ={})
    yield manager
    await manager.stop_system("test")


def states(manager: Manager) -> dict[str, str]:
    return {s.name: s.state for s in manager.snapshot().services}


async def test_starts_and_stops_the_system(manager: Manager):
    await manager.start_system()
    async with asyncio.timeout(30):  # only against hangs: a slow CI runner takes a while
        while manager.snapshot().scenario is None:  # noqa: ASYNC110 - simplest in tests
            await asyncio.sleep(0.01)
    assert states(manager) == {"game": "running", "overlay": "running"}
    assert manager.snapshot().scenario == ScenarioInfo(
        name="all",
        actions=["toys.open_box", "toys.wave"],
    )

    await manager.stop_service("overlay")
    assert states(manager) == {"game": "running", "overlay": "stopped"}

    await manager.stop_system("test")
    assert states(manager) == {"game": "stopped", "overlay": "stopped"}


async def test_invalid_config_is_reported_and_can_be_fixed(manager: Manager, config: Path):
    broken = (config / "app.toml").read_text(encoding="utf-8").replace('"toys"', '"nope"')
    (config / "app.toml").write_text(broken, encoding="utf-8")
    await manager.start_system()

    snapshot = manager.snapshot()
    assert snapshot.system.built is False
    assert "'nope' is enabled but not installed" in (snapshot.system.config_error or "")
    assert snapshot.services == []

    fixed = (config / "app.toml").read_text(encoding="utf-8").replace('"nope"', '"toys"')
    (config / "app.toml").write_text(fixed, encoding="utf-8")
    await manager.start_system()
    assert manager.snapshot().system.config_error is None
    assert states(manager)["game"] == "running"


async def test_starting_a_stopped_system_rereads_the_config(manager: Manager, config: Path):
    await manager.start_system()
    first = manager.system
    manager.config_saved()
    assert manager.snapshot().system.config_changed is True

    await manager.start_system()  # already running: same system
    assert manager.system is first

    await manager.restart_system("test")
    assert manager.system is not first
    assert manager.snapshot().system.config_changed is False


async def test_bus_messages_reach_listeners_and_history(manager: Manager):
    manager.build()
    queue = manager.listen()
    assert manager.system is not None
    await manager.system.bus.publish(SceneChanged(scene="Lobby"))

    update = queue.get_nowait()
    assert isinstance(update, MessageEntry)
    assert update.kind == "event"
    assert update.name == "SceneChanged"
    assert update.data == {"scene": "Lobby"}
    assert manager.history[-1] == update


async def test_observers_survive_rebuilds(manager: Manager):
    seen: list[str] = []

    async def record(event: SceneChanged) -> None:
        seen.append(event.scene)

    manager.build()
    manager.observe(SceneChanged, record)
    manager.build()
    assert manager.system is not None
    await manager.system.bus.publish(SceneChanged(scene="Lobby"))
    assert seen == ["Lobby"]


async def test_operator_prompts_are_shown_until_cleared(manager: Manager):
    manager.build()
    assert manager.system is not None
    bus = manager.system.bus
    await bus.publish(
        OperatorPromptRaised(key="x.login", service="x", text="Log in", url="https://a")
    )
    assert [p.text for p in manager.snapshot().prompts] == ["Log in"]

    await bus.publish(OperatorPromptCleared(key="x.login"))
    assert manager.snapshot().prompts == []


async def test_connection_states_are_shown_while_the_service_runs(manager: Manager):
    await manager.start_system()
    assert manager.system is not None
    await manager.system.bus.publish(
        ConnectionStateChanged(
            service="overlay",
            target="Somewhere",
            state="disconnected",
            detail="refused",
            retry_in_seconds=2,
        )
    )

    def connections() -> dict[str, list[ConnectionInfo]]:
        return {s.name: s.connections for s in manager.snapshot().services}

    [connection] = connections()["overlay"]
    assert (connection.target, connection.state, connection.detail) == (
        "Somewhere",
        "disconnected",
        "refused",
    )
    assert connection.retry_in_seconds == 2

    await manager.stop_service("overlay")
    assert connections()["overlay"] == []


# --- web ----------------------------------------------------------------------------


@pytest.fixture
async def server(manager: Manager) -> AsyncGenerator[str]:
    web = WebServer(manager)
    async with web.running():
        yield f"127.0.0.1:{web.bound_port}"


@pytest.fixture
async def client(server: str) -> AsyncGenerator[httpx2.AsyncClient]:
    async with httpx2.AsyncClient(
        base_url=f"http://{server}", headers={"X-Tgame": "1"}, timeout=10
    ) as client:
        yield client


async def test_every_page_path_answers_with_the_app_shell(client: httpx2.AsyncClient):
    for path in ("/", "/settings", "/some/future/page"):
        response = await client.get(path)
        assert response.status_code == 200
        assert '<script type="module" src="/static/app.js">' in response.text
        assert response.headers["cache-control"] == "no-store"
    for name in ("app.js", "pages.js", "shell.js", "store.js", "dashboard.js", "settings.js"):
        assert (await client.get(f"/static/{name}")).status_code == 200, name
    assert (await client.get("/static/common/kit.js")).status_code == 200
    assert (await client.get("/static/common/form/form.js")).status_code == 200
    assert (await client.get("/static/nope.js")).status_code == 404


async def test_system_and_services_via_http(client: httpx2.AsyncClient):
    response = await client.post("/api/system/start")
    assert response.status_code == 200
    assert {s["name"] for s in response.json()["services"]} == {"game", "overlay"}

    stopped = (await client.post("/api/services/overlay/stop")).json()
    assert {s["name"]: s["state"] for s in stopped["services"]}["overlay"] == "stopped"
    assert (await client.post("/api/services/nope/start")).status_code == 404
    assert (await client.post("/api/system/explode")).status_code == 422


async def test_stop_and_restart_log_their_reason_first(
    client: httpx2.AsyncClient, caplog: pytest.LogCaptureFixture
):
    await client.post("/api/system/start")
    for action, first in (
        ("restart", "Restarting the system: Restart in the manager UI"),
        ("stop", "Stopping the system: Stop in the manager UI"),
    ):
        caplog.clear()
        with caplog.at_level(logging.INFO):
            await client.post(f"/api/system/{action}")
        lines = [m for m in caplog.messages if "the system: " in m or m.endswith(": stopping")]
        assert lines == [first, "Service overlay: stopping", "Service game: stopping"]


async def test_requests_without_the_header_are_refused(client: httpx2.AsyncClient):
    response = await client.post("/api/system/stop", headers={"X-Tgame": ""})
    assert response.status_code == 200, "an empty header still counts"
    del client.headers["X-Tgame"]
    assert (await client.post("/api/system/stop")).status_code == 403
    assert (await client.get("/api/state")).status_code == 200, "reading is fine"


async def test_foreign_host_header_is_refused(client: httpx2.AsyncClient):
    response = await client.get("/api/state", headers={"Host": "evil.example:80"})
    assert response.status_code == 400


async def test_settings_sections_include_discovered_features(client: httpx2.AsyncClient):
    keys = [s["key"] for s in (await client.get("/api/config")).json()]
    assert keys[:6] == ["app", "scenarios", "overlay", "web", "obs", "twitch"]
    assert "features/toys" in keys
    assert keys[-1] == "manager"

    view = (await client.get("/api/config/features/toys")).json()
    assert "settings" in view["schema"]["properties"]
    assert view["value"]["actions"]["open_box"]["enabled"] is True
    assert (await client.get("/api/config/nope")).status_code == 404


async def test_saving_settings_marks_the_system_as_changed(
    client: httpx2.AsyncClient, manager: Manager, config: Path
):
    await client.post("/api/system/start")
    view = (await client.get("/api/config/obs")).json()
    value = {**view["value"], "port": 4456}

    response = await client.put(
        "/api/config/obs", json={"value": value, "version": view["version"]}
    )

    assert response.status_code == 200
    assert response.json()["changed"] == [["port"]]
    assert "port = 4456" in (config / "obs.toml").read_text(encoding="utf-8")
    assert manager.snapshot().system.config_changed is True

    stale = await client.put("/api/config/obs", json={"value": value, "version": view["version"]})
    assert stale.status_code == 409


async def test_invalid_settings_come_back_with_field_errors(client: httpx2.AsyncClient):
    view = (await client.get("/api/config/scenarios")).json()
    value = {**view["value"], "fallback": "missing"}

    response = await client.put(
        "/api/config/scenarios", json={"value": value, "version": view["version"]}
    )

    assert response.status_code == 422
    assert "missing" in response.json()["detail"]

    view = (await client.get("/api/config/obs")).json()
    response = await client.put(
        "/api/config/obs",
        json={"value": {**view["value"], "port": "x"}, "version": view["version"]},
    )
    assert response.status_code == 422
    assert response.json()["errors"][0]["path"] == ["port"]


async def test_settings_export_and_import_one_section(
    client: httpx2.AsyncClient, manager: Manager, config: Path
):
    exported = await client.get("/api/config/features/toys/export?content=full")
    assert exported.status_code == 200
    assert 'filename="features-toys.toml"' in exported.headers["content-disposition"]
    assert 'section = "features/toys"' in exported.text
    assert "[settings.shelf]" in exported.text
    obs = (await client.get("/api/config/obs/export")).text
    assert "enabled = false" in obs

    text = obs.replace("enabled = false", "enabled = false\nport = 4999")
    response = await client.post("/api/config/obs/import", json={"text": text, "mode": "add"})
    assert response.json()["changed"] == [], "add keeps the current port"
    response = await client.post("/api/config/obs/import", json={"text": text, "mode": "override"})
    result = response.json()
    assert result["changed"] == [["port"]]
    assert result["value"]["port"] == 4999
    assert result["replace"] is False
    assert "4999" not in (config / "obs.toml").read_text(encoding="utf-8"), "only a preview"

    wrong = await client.post("/api/config/web/import", json={"text": obs, "mode": "add"})
    assert wrong.status_code == 422
    assert "not 'web'" in wrong.json()["detail"]
    invalid = await client.post(
        "/api/config/obs/import", json={"text": "port = 'x'", "mode": "override"}
    )
    assert invalid.json()["errors"][0]["path"] == ["port"]

    view = (await client.get("/api/config/obs")).json()
    response = await client.post(
        "/api/config/obs/import", json={"text": "port = 4998\n", "mode": "replace"}
    )
    saved = await client.put(
        "/api/config/obs",
        json={"value": response.json()["value"], "version": view["version"], "replace": True},
    )
    assert saved.status_code == 200
    assert (config / "obs.toml").read_text(encoding="utf-8") == "port = 4998\n"


async def test_settings_export_and_import_all_sections(
    client: httpx2.AsyncClient, manager: Manager, config: Path
):
    exported = await client.get("/api/config/export")
    assert 'filename="tgame-settings.toml"' in exported.headers["content-disposition"]
    text = exported.text.replace("enabled = false", "enabled = false\nport = 4999")

    request = {"text": text, "mode": "override"}
    preview = (await client.post("/api/config/import", json=request)).json()
    assert preview["applied"] is False
    changes = {s["key"]: s["changed"] for s in preview["sections"]}
    assert changes["obs"] == [["port"]]
    assert all(not c for key, c in changes.items() if key != "obs")
    assert "4999" not in (config / "obs.toml").read_text(encoding="utf-8")

    versions = {s["key"]: s["version"] for s in preview["sections"]}
    obs_file = config / "obs.toml"
    obs_file.write_text(obs_file.read_text(encoding="utf-8") + "# edited by hand\n", "utf-8")
    apply = {**request, "apply": True, "versions": versions}
    stale = await client.post("/api/config/import", json=apply)
    assert stale.status_code == 409, "obs.toml changed after the preview"

    preview = (await client.post("/api/config/import", json=request)).json()
    versions = {s["key"]: s["version"] for s in preview["sections"]}
    applied = await client.post("/api/config/import", json={**apply, "versions": versions})
    assert applied.json()["applied"] is True
    assert "port = 4999" in obs_file.read_text(encoding="utf-8")
    assert manager.snapshot().system.config_changed is False, "no system was built yet"


async def test_errors_have_one_shape(client: httpx2.AsyncClient):
    await client.post("/api/system/start")
    missing = await client.post("/api/services/nope/start")
    assert missing.json() == {"detail": "No service named 'nope'", "errors": []}

    invalid = await client.put("/api/config/obs", json={"version": "v"})
    assert invalid.status_code == 422
    assert invalid.json()["detail"] == "Invalid request"
    assert invalid.json()["errors"][0]["path"] == ["body", "value"]

    assert (await client.get("/api/nope")).json() == {"detail": "Not found", "errors": []}


async def test_websocket_messages_follow_the_contract(server: str, manager: Manager):
    await manager.start_system()
    contract: TypeAdapter[UiMessage] = TypeAdapter(UiMessage)
    async with websockets.connect(f"ws://{server}/ws") as socket:
        history = contract.validate_json(await socket.recv())
        state = contract.validate_json(await socket.recv())
    assert isinstance(history, History)
    assert isinstance(state, StateSnapshot)
    assert history.entries, "the startup messages"


async def receive(socket: Any, kind: str) -> dict[str, Any]:
    while True:
        update: dict[str, Any] = json.loads(await asyncio.wait_for(socket.recv(), timeout=30))
        if update["type"] == kind:
            return update


async def test_websocket_sends_history_state_and_live_messages(server: str, manager: Manager):
    await manager.start_system()
    async with websockets.connect(f"ws://{server}/ws") as socket:
        history = await receive(socket, "history")
        seen = {e.get("name") for e in history["entries"]}
        assert (await receive(socket, "state"))["system"]["built"] is True

        assert manager.system is not None
        await manager.system.bus.publish(Demo(note="hi"))
        demo = None
        while demo is None or "ScenarioChanged" not in seen:  # startup may still be going on
            message = await receive(socket, "message")
            seen.add(message["name"])
            if message["name"] == "Demo":
                demo = message
        assert demo["data"] == {"note": "hi"}


async def test_websocket_from_another_site_is_refused(server: str):
    with pytest.raises(InvalidStatus):
        async with websockets.connect(f"ws://{server}/ws", origin="http://evil.example"):  # pyright: ignore[reportArgumentType]
            pass


class Demo(Event):
    note: str


async def ask[R: Event](manager: Manager, message: Any, reply_type: type[R]) -> R:
    assert manager.system is not None
    return await request(manager.system.bus, message, reply_type, reply_within=1)


async def test_features_read_and_save_their_settings_over_the_bus(manager: Manager, config: Path):
    manager.build()
    reported = await ask(manager, FeatureSettingsRequested(feature="toys"), FeatureSettingsReported)
    assert reported.settings is not None
    assert reported.error is None
    save = SaveFeatureSettings(
        feature="toys",
        settings={**reported.settings, "page_title": "Renamed"},
        version=reported.version,
    )
    saved = await ask(manager, save, FeatureSettingsSaved)
    assert saved.outcome == "saved", (saved.message, saved.problems)
    assert saved.version != reported.version
    assert 'page_title = "Renamed"' in (config / "features" / "toys.toml").read_text(
        encoding="utf-8"
    )
    assert manager.snapshot().system.config_changed is True

    again = await ask(manager, save, FeatureSettingsSaved)
    assert again.outcome == "stale", "the version from before the save is outdated"


async def test_invalid_feature_settings_are_refused_with_paths(manager: Manager, config: Path):
    manager.build()
    reported = await ask(manager, FeatureSettingsRequested(feature="toys"), FeatureSettingsReported)
    assert reported.settings is not None
    save = SaveFeatureSettings(
        feature="toys", settings={**reported.settings, "page_title": ""}, version=reported.version
    )
    saved = await ask(manager, save, FeatureSettingsSaved)
    assert saved.outcome == "invalid"
    assert saved.problems or saved.message
    assert all(p.path[:1] != ("settings",) for p in saved.problems)
    assert not (config / "features" / "toys.toml").exists()

    unknown = await ask(manager, FeatureSettingsRequested(feature="nope"), FeatureSettingsReported)
    assert unknown.settings is None


async def test_features_read_and_save_triggers_over_the_bus(manager: Manager, config: Path):
    file = config / "features" / "toys.toml"
    file.parent.mkdir(exist_ok=True)
    file.write_text('# mine\n[settings]\npage_title = "Deck"\n', encoding="utf-8")
    manager.build()
    request_ = FeatureSettingsRequested(feature="toys")
    reported = await ask(manager, request_, FeatureSettingsReported)
    assert reported.triggers["open_box"] == ()
    assert reported.triggers["wave"] == (ChatCommandTrigger(command="wave"),)
    assert reported.locked_triggers == ()

    reward = ChannelPointTrigger(title="Open it", cost=5, args={"box": "gone/box"})
    save = SaveFeatureTriggers(
        feature="toys", action="open_box", triggers=(reward,), version=reported.version
    )
    saved = await ask(manager, save, FeatureSettingsSaved)
    assert saved.outcome == "saved", (saved.message, saved.problems)
    assert manager.snapshot().system.config_changed is True
    text = file.read_text(encoding="utf-8")
    assert text.startswith('# mine\n[settings]\npage_title = "Deck"\n')
    assert "cooldown_seconds" not in text
    again = await ask(manager, request_, FeatureSettingsReported)
    assert again.triggers == {**reported.triggers, "open_box": (reward,)}

    assert (await ask(manager, save, FeatureSettingsSaved)).outcome == "stale"
    broken = reward.model_copy(update={"args": {}})
    refused = await ask(
        manager,
        save.model_copy(update={"triggers": (broken,), "version": again.version}),
        FeatureSettingsSaved,
    )
    assert (refused.outcome, "args.box is missing" in refused.message) == ("invalid", True)
    unknown = await ask(
        manager,
        save.model_copy(update={"action": "nope", "version": again.version}),
        FeatureSettingsSaved,
    )
    assert (unknown.outcome, "no action 'nope'" in unknown.message) == ("invalid", True)
    assert file.read_text(encoding="utf-8") == text


async def test_triggers_from_a_local_file_are_locked(manager: Manager, config: Path):
    file = config / "features" / "toys.local.toml"
    file.parent.mkdir(exist_ok=True)
    file.write_text("[actions.open_box]\ntriggers = []\n", encoding="utf-8")
    manager.build()
    reported = await ask(manager, FeatureSettingsRequested(feature="toys"), FeatureSettingsReported)
    assert reported.locked_triggers == ("open_box",)
    assert reported.locked == ()
    save = SaveFeatureTriggers(
        feature="toys",
        action="open_box",
        triggers=(ChatCommandTrigger(command="o", args={"box": "a/b"}),),
        version=reported.version,
    )
    refused = await ask(manager, save, FeatureSettingsSaved)
    assert refused.outcome == "invalid"
    assert [p.path for p in refused.problems] == [()]


async def test_snapshot_exposes_web_ui_links(manager: Manager):
    manager.build()
    snapshot = manager.snapshot()
    assert [(ui.name, ui.url) for ui in snapshot.web_uis] == [
        ("Overlay", "http://localhost:0/"),
        ("Player page", "http://localhost:0/"),
    ]


async def test_the_state_has_the_overlays_and_the_stages(client: httpx2.AsyncClient):
    state = (await client.get("/api/state")).json()
    assert (state["overlays"], state["stages"]) == ([], []), "nothing is built yet"

    await client.post("/api/system/start")
    async with asyncio.timeout(20):
        while not (state := (await client.get("/api/state")).json())["stages"]:  # noqa: ASYNC110
            await asyncio.sleep(0.02)
    general, shelf = state["overlays"]
    assert (general["key"], general["stage"], general["pages"]) == (None, None, 0)
    assert shelf["key"] == "toys.shelf"
    assert shelf["title"] == "Toy shelf"
    assert shelf["url"] == f"{general['url']}o/toys/shelf"
    assert shelf["stage"] == "main"
    assert state["stages"] == [{"stage": "main", "running": None, "waiting": []}]

    stopped = (await client.post("/api/services/game/stop")).json()
    assert stopped["stages"] == []


async def test_cancelling_a_show_starts_the_next(client: httpx2.AsyncClient, manager: Manager):
    await client.post("/api/system/start")
    assert manager.system is not None
    for _ in range(2):
        manager.system.demo.start(60)

    async def running(title: str) -> dict[str, Any]:
        while True:
            for stage in (await client.get("/api/state")).json()["stages"]:
                if stage["running"] is not None and stage["running"]["title"] == title:
                    return stage
            await asyncio.sleep(0.02)

    async with asyncio.timeout(20):
        first = await running("Demo 1")
        assert [show["title"] for show in first["waiting"]] == ["Demo 2"]
        body = {"show": first["running"]["show"]}
        assert (await client.post("/api/stages/main/cancel", json=body)).status_code == 200
        second = await running("Demo 2")
        # A second click comes too late, and doesn't hit the next one.
        assert (await client.post("/api/stages/main/cancel", json=body)).status_code == 200
        await asyncio.sleep(0.1)
        assert await running("Demo 2") == second
