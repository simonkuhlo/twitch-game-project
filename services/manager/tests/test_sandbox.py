"""``tgame sandbox`` next to a game: isolated from it, with demo data or a copy of its data."""

import asyncio
import logging
import socket
import sqlite3
from collections.abc import AsyncGenerator, Callable, Iterator, Mapping
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Any

import httpx2
import pytest

from tg_manager.cli import run_sandbox, serve
from tg_manager.manager import Manager
from tg_manager.sandbox import Sandbox, prepare_sandbox
from tg_manager.web import WebServer
from tg_runtime import (
    ConsoleFormatter,
    FeatureContext,
    FeatureDefinition,
    FeatureDemo,
    discover_features,
)
from tg_twitch_gateway import TwitchSettings

HEADERS = {"X-Tgame": "1"}
SECRET = "do-not-copy"


@pytest.fixture
def game(tmp_path: Path) -> Path:
    """The folder of a game that is live on the internet, with OBS, Twitch and players."""
    root = tmp_path / "game"
    config, data = root / "config", root / "data"
    (config / "features").mkdir(parents=True)
    (data / "cards" / "collections" / "mine").mkdir(parents=True)
    files = {
        "app.toml": '[features]\nenabled = ["cards"]\n',
        "app.local.toml": f'[storage]\ndata_dir = "{data.as_posix()}"\n',
        "manager.toml": (
            'open_browser = "always"\nhost = "0.0.0.0"\n[log]\nfile = "live.jsonl"\n'
            "[sandbox]\nmanager_port = 0\noverlay_port = 0\nweb_port = 0\n"
        ),
        "obs.toml": "enabled = true\n",
        "obs.local.toml": f'password = "{SECRET}"\n',
        "twitch.toml": f'enabled = true\nclient_id = "{SECRET}"\n',
        "twitch.local.toml": f'client_id = "{SECRET}"\n',
        "web.toml": 'host = "0.0.0.0"\npublic_url = "https://game.example"\nadmins = ["a_mod"]\n',
        "web.local.toml": "port = 8092\n",
        "scenarios.toml": 'fallback = "all"\n[scenarios.all]\nactions = ["*"]\n',
        "features/cards.toml": '[settings]\ncollections = ["mine"]\npage_title = "My cards"\n',
    }
    for name, text in files.items():
        (config / name).write_text(text, encoding="utf-8")
    demo = discover_features()["cards"].demo
    assert demo is not None
    assert demo.files is not None
    cards = (demo.files / "collections" / "demo" / "collection.toml").read_bytes()
    (data / "cards" / "collections" / "mine" / "collection.toml").write_bytes(cards)
    for name in ("twitch-token.json", "web.sqlite3", "twitch.sqlite3"):
        (data / name).write_text(SECRET, encoding="utf-8")
    return root


def contents(root: Path) -> dict[str, tuple[bytes, int]]:
    return {
        path.relative_to(root).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
        for path in root.rglob("*")
        if path.is_file()
    }


async def prepare(
    tmp_path: Path,
    config: Path,
    *,
    real_data: bool = False,
    available: Mapping[str, FeatureDefinition[Any]] | None = None,
) -> Sandbox:
    folder = tmp_path / "sandbox"
    folder.mkdir()
    return await prepare_sandbox(
        folder, config, real_data=real_data, environ={}, available=available
    )


@asynccontextmanager
async def running(sandbox: Sandbox) -> AsyncGenerator[tuple[Manager, httpx2.AsyncClient, str]]:
    """The manager, a client of its UI, and the player page's address."""
    manager = sandbox.manager()
    web = WebServer(manager)
    async with web.running():
        try:
            await manager.start_system()
            assert manager.system is not None, manager.config_error
            player = manager.system.game.web
            assert player is not None
            await until(lambda: player.bound_port is not None)
            base = f"http://127.0.0.1:{web.bound_port}"
            async with httpx2.AsyncClient(base_url=base, headers=HEADERS, timeout=20) as client:
                yield manager, client, f"http://127.0.0.1:{player.bound_port}"
        finally:
            await manager.stop_system("test")


async def until(condition: Callable[[], object]) -> None:
    async with asyncio.timeout(20):
        while not condition():  # noqa: ASYNC110 - polling is simplest in tests
            await asyncio.sleep(0.02)


async def test_the_game_is_not_touched(tmp_path: Path, game: Path, monkeypatch: pytest.MonkeyPatch):
    # Variables of the terminal are meant for the game.
    monkeypatch.setenv("TGAME_OBS__ENABLED", "true")
    monkeypatch.setenv("TGAME_WEB__HOST", "0.0.0.0")
    before = contents(game)
    sandbox = await prepare(tmp_path, game / "config")
    async with running(sandbox) as (manager, _, _):
        assert manager.system is not None
        assert manager.system.supervisor.names == ["game", "overlay"], "neither OBS nor Twitch"
        web = manager.system.game.web
        assert web is not None
        assert (web.settings.host, web.settings.public_url) == ("127.0.0.1", None)
        assert web.settings.admins == ["dev-Admin"]
        assert manager.system.overlay.settings.host == "127.0.0.1"
        assert manager.settings.host == "127.0.0.1"
        assert manager.settings.log.file is None
        assert manager.settings.open_browser == "never"
        twitch = manager.store.load("twitch", TwitchSettings)
        for path in (twitch.token_file, twitch.state_file):
            assert path.is_relative_to(tmp_path / "sandbox")
    assert contents(game) == before


@pytest.mark.parametrize("real_data", [False, True])
async def test_secrets_and_logins_are_not_copied(tmp_path: Path, game: Path, real_data: bool):
    (game / "config" / "twitch.toml").write_text("enabled = true\n", encoding="utf-8")
    sandbox = await prepare(tmp_path, game / "config", real_data=real_data)
    copied = contents(sandbox.config_dir.parent)
    assert not [name for name in copied if name.endswith(".local.toml")]
    assert not [name for name, (content, _) in copied.items() if SECRET.encode() in content]


async def test_an_admin_logs_in_without_twitch(tmp_path: Path, game: Path):
    sandbox = await prepare(tmp_path, game / "config")
    async with running(sandbox) as (_, _, player), httpx2.AsyncClient(headers=HEADERS) as browser:
        session = (await browser.get(f"{player}/api/session")).json()
        [admin] = session["dev_admins"]
        assert (await browser.get(f"{player}/api/admin/players")).status_code in (401, 403)

        await browser.post(f"{player}/api/login/dev", json={"name": admin})

        assert set(browser.cookies) == {"tgame_sandbox_session"}, "the game's login stays"
        assert (await browser.get(f"{player}/api/session")).json()["admin"] is True
        found = await browser.get(f"{player}/api/admin/players")
        assert found.status_code == 200
        assert "Alice" in found.text, "the demo players are there"


async def test_nothing_can_be_connected_from_a_sandbox(tmp_path: Path, game: Path):
    sandbox = await prepare(tmp_path, game / "config")
    obs = {"host": "127.0.0.1", "port": 4455, "password": ""}
    async with running(sandbox) as (manager, client, _):
        for method, path, body in [
            ("PUT", "/api/setup/obs", obs),
            ("GET", "/api/setup/obs/scenes", None),
            ("POST", "/api/setup/obs/overlay", {"scene": "Lobby"}),
            ("PUT", "/api/setup/twitch", {"client_id": "abcdefghij0123456789"}),
            ("POST", "/api/setup/twitch/change-account", None),
            ("PUT", "/api/setup/internet", {"address": "game.example"}),
        ]:
            answer = await client.request(method, path, json=body)
            assert answer.status_code == 409, path
            assert "sandbox" in answer.text, path

        # Writing the files doesn't help: the sandbox's own values win.
        config = sandbox.config_dir
        (config / "obs.toml").write_text("enabled = true\n", encoding="utf-8")
        (config / "web.toml").write_text('public_url = "https://x.example"\n', encoding="utf-8")
        await manager.restart_system("test")
        assert manager.system is not None
        assert manager.system.supervisor.names == ["game", "overlay"]
        web = manager.system.game.web
        assert web is not None
        assert web.settings.public_url is None


async def test_real_data_is_a_copy_with_the_games_settings(tmp_path: Path, game: Path):
    # The game's own database, written by a sandbox with its settings.
    first = tmp_path / "first"
    first.mkdir()
    made = await prepare_sandbox(first, game / "config", environ={})
    database = game / "data" / "cards.sqlite3"
    (made.config_dir.parent / "data" / "cards.sqlite3").replace(database)
    with closing(sqlite3.connect(database, autocommit=False)) as game_is_playing:
        game_is_playing.execute("UPDATE players SET display_name = 'Not saved yet'")
        before = contents(game / "config")
        sandbox = await prepare(tmp_path, game / "config", real_data=True)
        game_is_playing.rollback()
    data = tmp_path / "sandbox" / "data"
    with closing(sqlite3.connect(data / "cards.sqlite3")) as db:
        names = {name for (name,) in db.execute("SELECT display_name FROM players")}
        assert "Alice" in names
        assert "Not saved yet" not in names
        db.execute("DELETE FROM players WHERE display_name = 'Newcomer'")
        db.commit()
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT 1 FROM players WHERE display_name = 'Newcomer'").fetchone()
    assert (data / "cards" / "collections" / "mine" / "collection.toml").is_file()
    assert contents(game / "config") == before
    async with running(sandbox) as (_, _, player), httpx2.AsyncClient() as browser:
        session = (await browser.get(f"{player}/api/session")).json()
        assert [page["title"] for page in session["pages"]] == ["My cards"]


async def test_a_feature_brings_its_demo(tmp_path: Path):
    """The command knows no feature: whatever one supplies is used."""
    template = discover_features()["cards"]
    root = tmp_path / "feature"
    (root / "files").mkdir(parents=True)
    (root / "files" / "note.txt").write_text("hello", encoding="utf-8")
    (root / "defaults.toml").write_text("[settings]\n", encoding="utf-8")
    (root / "demo.toml").write_text("# demo\n[settings]\n", encoding="utf-8")
    seen: list[str] = []

    async def fill(ctx: FeatureContext[Any]) -> None:
        assert ctx.feature.files_dir is not None
        seen.append((ctx.feature.files_dir / "note.txt").read_text(encoding="utf-8"))
        storage = ctx.open_storage(["CREATE TABLE things (name TEXT)"])
        await storage.run(lambda db: db.execute("INSERT INTO things VALUES ('one')"))

    demo = FeatureDemo[Any](config=root / "demo.toml", files=root / "files", fill=fill)
    available = {
        key: FeatureDefinition[Any](
            key=key,
            root=root,
            settings_model=template.settings_model,
            setup=lambda ctx: None,
            demo=demo if key == "toys" else None,
        )
        for key in ("toys", "plain")
    }
    config = tmp_path / "config"
    (config / "features").mkdir(parents=True)
    (config / "app.toml").write_text('[features]\nenabled = ["toys", "plain"]\n', encoding="utf-8")
    (config / "features" / "plain.toml").write_text("[settings]\nmine = 1\n", encoding="utf-8")

    sandbox = await prepare(tmp_path, config, available=available)

    assert seen == ["hello"]
    copied = sandbox.config_dir / "features"
    assert (copied / "toys.toml").read_text(encoding="utf-8").startswith("# demo")
    assert not (copied / "plain.toml").exists(), "without a demo: the defaults"
    with closing(sqlite3.connect(tmp_path / "sandbox" / "data" / "toys.sqlite3")) as db:
        assert db.execute("SELECT name FROM things").fetchall() == [("one",)]


async def test_the_addresses_are_printed_and_no_browser_opens(
    tmp_path: Path, game: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    opened: list[str] = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    waiting = asyncio.Event()

    async def wait() -> None:
        waiting.set()

    monkeypatch.setattr("tg_manager.cli.run_forever", wait)
    sandbox = await prepare(tmp_path, game / "config")
    await serve(sandbox.manager(), dev_console=False)
    out = capsys.readouterr().out
    assert waiting.is_set()
    assert "Manager:" in out
    assert "/admin" in out
    assert ":0/" not in out, "the real ports"
    assert opened == []


async def test_a_taken_port_is_reported(
    tmp_path: Path, game: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    async def wait() -> None: ...

    monkeypatch.setattr("tg_manager.cli.run_forever", wait)
    with socket.create_server(("127.0.0.1", 0)) as taken:
        manager_toml = game / "config" / "manager.toml"
        text = manager_toml.read_text(encoding="utf-8")
        port = taken.getsockname()[1]
        text = text.replace("web_port = 0", f"web_port = {port}")
        manager_toml.write_text(text, encoding="utf-8")
        sandbox = await prepare(tmp_path, game / "config")
        await serve(sandbox.manager(), dev_console=False)
    assert "Didn't start: game" in capsys.readouterr().out


@pytest.fixture
def own_console(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """``run_sandbox`` logs to the stderr of this test, which is closed afterwards: take its
    handler out again, or every later test would log to a closed file."""
    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    monkeypatch.setattr("tg_manager.logs._console", None)
    yield
    for handler in list(root.handlers):
        if handler not in before and handler.formatter.__class__ is ConsoleFormatter:
            root.removeHandler(handler)
    root.setLevel(level)


@pytest.mark.usefixtures("own_console")
def test_the_folder_is_deleted_at_the_end(
    tmp_path: Path, game: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(temp))
    folders: list[Path] = []

    async def wait() -> None:
        folders.extend(temp.iterdir())
        raise KeyboardInterrupt

    monkeypatch.setattr("tg_manager.cli.run_forever", wait)
    assert run_sandbox(game / "config", real_data=False) == 0
    assert len(folders) == 1
    assert list(temp.iterdir()) == []

    (game / "config" / "manager.toml").write_text("prot = 1\n", encoding="utf-8")
    assert run_sandbox(game / "config", real_data=False) == 2
    assert "prot" in capsys.readouterr().err
    assert list(temp.iterdir()) == []
