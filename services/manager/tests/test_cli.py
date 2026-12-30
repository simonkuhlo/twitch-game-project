"""The command line entry point."""

import argparse
import asyncio
import io
import logging
from pathlib import Path

import pytest

from tg_contracts import (
    Event,
    LiveCueEnded,
    LiveCueStarted,
    LiveCueUpdated,
    OverlayReported,
    OverlayUpdated,
)
from tg_manager.api import MessageEntry
from tg_manager.cli import safe_console, serve
from tg_manager.config_cli import config_parser, run_config
from tg_manager.manager import Manager, ManagerSettings


def test_safe_console_prints_what_the_code_page_cannot_show():
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252")
    safe_console(stream)
    print("[chat] ⚔️ Alice 🏆", file=stream)
    stream.flush()
    assert raw.getvalue().decode("cp1252").startswith("[chat] \\u2694")


# --- tgame config ----------------------------------------------------------------------


def write_config(root: Path) -> Path:
    config = root / "config"
    config.mkdir()
    data = (root / "data").as_posix()
    (config / "app.toml").write_text(
        f'[features]\nenabled = ["toys"]\n[storage]\ndata_dir = "{data}"\n', encoding="utf-8"
    )
    (config / "obs.toml").write_text("# mine\nenabled = false\nport = 4455\n", encoding="utf-8")
    (config / "scenarios.toml").write_text(
        'fallback = "all"\n[scenarios.all]\nactions = ["*"]\n', encoding="utf-8"
    )
    return config


def tgame_config(config: Path, *argv: str) -> tuple[int, str, str]:
    config_option = argparse.ArgumentParser(add_help=False)
    config_option.add_argument("--config", type=Path, default=config)
    args = config_parser(config_option).parse_args(argv)
    out, err = io.StringIO(), io.StringIO()
    code = run_config(args, environ={}, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


@pytest.fixture
def config(tmp_path: Path) -> Path:
    return write_config(tmp_path)


def test_config_export_prints_or_writes_a_file(config: Path, tmp_path: Path):
    code, out, _ = tgame_config(config, "export", "obs")
    assert code == 0
    assert 'section = "obs"' in out
    assert "port = 4455" in out

    target = tmp_path / "all.toml"
    code, out, _ = tgame_config(config, "export", "--all", "--full", "-o", str(target))
    assert code == 0
    exported = target.read_text(encoding="utf-8")
    assert '["features/toys".settings.shelf]' in exported
    assert "[manager]" in exported

    assert tgame_config(config, "export")[0] == 2
    code, _, err = tgame_config(config, "export", "nope")
    assert code == 2
    assert "There is no settings page 'nope'" in err


def test_config_import_one_page(config: Path, tmp_path: Path):
    _, exported, _ = tgame_config(config, "export", "obs")
    file = tmp_path / "obs.toml"
    file.write_text(exported.replace("4455", "4460"), encoding="utf-8")

    code, out, _ = tgame_config(config, "import", str(file), "--mode", "override", "--dry-run")
    assert (code, out) == (0, "obs: port\n")
    assert "4460" not in (config / "obs.toml").read_text(encoding="utf-8")

    code, out, _ = tgame_config(config, "import", str(file), "--mode", "add")
    assert out == "obs: no changes\n"

    code, out, _ = tgame_config(config, "import", str(file), "--mode", "override")
    assert code == 0
    assert "Saved" in out
    assert (config / "obs.toml").read_text(encoding="utf-8").startswith("# mine\n")
    assert "port = 4460" in (config / "obs.toml").read_text(encoding="utf-8")

    file.write_text("port = 4470\n", encoding="utf-8")
    code, _, err = tgame_config(config, "import", str(file), "--mode", "replace")
    assert code == 2
    assert "no tgame_export table: pass --section" in err
    args = ("import", str(file), "--mode", "replace", "--section", "obs")
    code, out, _ = tgame_config(config, *args)
    assert code == 0
    assert "Warning (obs): The file has no tgame_export table" in out
    assert (config / "obs.toml").read_text(encoding="utf-8") == "port = 4470\n"


def test_config_import_all_and_rejections(config: Path, tmp_path: Path):
    _, exported, _ = tgame_config(config, "export", "--all")
    file = tmp_path / "all.toml"
    file.write_text(exported.replace("port = 4455", "port = 4480"), encoding="utf-8")
    code, out, _ = tgame_config(config, "import", str(file), "--mode", "override")
    assert code == 0
    assert "obs: port" in out
    assert "port = 4480" in (config / "obs.toml").read_text(encoding="utf-8")

    file.write_text('fallback = "nowhere"\n', encoding="utf-8")
    args = ("import", str(file), "--mode", "override", "--section", "scenarios")
    code, _, err = tgame_config(config, *args)
    assert code == 2, "the whole system is checked before saving"
    assert "nowhere" in err
    assert 'fallback = "all"' in (config / "scenarios.toml").read_text(encoding="utf-8")

    file.write_text("port = 'x'\n", encoding="utf-8")
    code, _, err = tgame_config(
        config, "import", str(file), "--mode", "override", "--section", "obs"
    )
    assert code == 2
    assert "  - port:" in err


# --- why the system stops ----------------------------------------------------------------


@pytest.fixture
def manager(config: Path) -> Manager:
    for name in ("overlay", "web"):
        (config / f"{name}.toml").write_text("port = 0\n", encoding="utf-8")
    return Manager(config, ManagerSettings(port=0, open_browser="never"), environ={})


def stop_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [m for m in caplog.messages if "the system: " in m or m.endswith(": stopping")]


SERVICES_STOP = ["Service overlay: stopping", "Service game: stopping"]


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("quit\n", "quit in the dev console"),
        ("exit\n", "exit in the dev console"),
        (None, "the dev console's input ended"),
    ],
)
async def test_the_dev_console_logs_why_it_stops(
    manager: Manager,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    line: str | None,
    reason: str,
):
    lines: asyncio.Queue[str | None] = asyncio.Queue()
    lines.put_nowait(line)
    monkeypatch.setattr("tg_manager.cli._stdin_lines", lambda: lines)
    caplog.set_level(logging.INFO)
    await serve(manager, dev_console=True)
    assert stop_lines(caplog) == [f"Stopping the system: {reason}", *SERVICES_STOP]


async def test_ctrl_c_is_logged_as_the_reason(manager: Manager, caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.INFO)
    task = asyncio.create_task(serve(manager, dev_console=False))
    # Not "Service overlay: running": that is logged just before the service gets its task.
    async with asyncio.timeout(30):
        while not any(m.startswith("Overlay at ") for m in caplog.messages):  # noqa: ASYNC110
            await asyncio.sleep(0.01)
    task.cancel()  # what asyncio.run() does on Ctrl+C
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stop_lines(caplog) == ["Stopping the system: Ctrl+C", *SERVICES_STOP]


async def test_an_error_is_logged_as_the_reason(
    manager: Manager, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    async def broken() -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr("tg_manager.cli.run_forever", broken)
    caplog.set_level(logging.INFO)
    with pytest.raises(RuntimeError, match="boom"):
        await serve(manager, dev_console=False)
    assert stop_lines(caplog) == ["Stopping the system: RuntimeError: boom", *SERVICES_STOP]


async def test_the_dev_console_controls_the_countdown(
    manager: Manager, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    lines: asyncio.Queue[str | None] = asyncio.Queue()
    monkeypatch.setattr("tg_manager.cli._stdin_lines", lambda: lines)
    seen: list[Event] = []

    async def record(event: Event) -> None:
        if isinstance(event, LiveCueStarted | LiveCueUpdated | LiveCueEnded):
            seen.append(event)

    manager.observe(Event, record)
    for line in ("countdown 90", "countdown pause", "countdown continue", "countdown end"):
        lines.put_nowait(line)
    for line in ("countdown 0", "countdown soon", "quit"):
        lines.put_nowait(line)
    await serve(manager, dev_console=True)

    started, paused, resumed, ended = seen
    assert isinstance(started, LiveCueStarted)
    assert started.state["seconds"] == 90
    assert isinstance(paused, LiveCueUpdated)
    assert paused.changes == {"paused": True}
    assert isinstance(resumed, LiveCueUpdated)
    assert isinstance(ended, LiveCueEnded)
    assert capsys.readouterr().out.count("Use 'countdown") == 2
    names = [entry.name for entry in manager.history if isinstance(entry, MessageEntry)]
    assert "LiveCueStarted" in names
    assert "LiveCueUpdated" not in names, "too many for the Events page"


async def test_the_dev_console_controls_the_demo(
    manager: Manager, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    lines: asyncio.Queue[str | None] = asyncio.Queue()
    monkeypatch.setattr("tg_manager.cli._stdin_lines", lambda: lines)
    seen: list[OverlayReported | OverlayUpdated] = []

    async def record(event: Event) -> None:
        if not isinstance(event, OverlayReported | OverlayUpdated):
            return
        if event.overlay == "overlay.demo" and (isinstance(event, OverlayUpdated) or event.state):
            seen.append(event)
            if isinstance(event, OverlayReported):  # it is shown now
                for line in ("demo pause", "demo continue", "demo 0", "demo end", "quit"):
                    lines.put_nowait(line)

    manager.observe(Event, record)
    lines.put_nowait("demo 90")
    async with asyncio.timeout(20):
        await serve(manager, dev_console=True)

    shown, paused, resumed = seen
    assert isinstance(shown, OverlayReported)
    assert shown.state["seconds"] == 90
    assert isinstance(paused, OverlayUpdated)
    assert paused.changes == {"paused": True}
    assert isinstance(resumed, OverlayUpdated)
    assert capsys.readouterr().out.count("Use 'demo") == 1
    names = [entry.name for entry in manager.history if isinstance(entry, MessageEntry)]
    assert "OverlayUpdated" not in names, "too many for the Events page"
