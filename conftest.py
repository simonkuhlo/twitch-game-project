"""Fixtures for the tests of every package: pages in Chromium, the overlay, a whole system.

pytest finds them by itself, so a feature's tests can use the overlay and a running system
without importing a service (the types are in ``tg_runtime.testing``). Nothing here knows a
feature.

The browser tests (``@pytest.mark.browser``) need Chromium for Playwright, installed once with
``uv run playwright install chromium``; without it they are skipped with that hint. On CI (the
``CI`` environment variable is set, as GitHub Actions does) a missing Chromium is an error
instead, so the tests can't be skipped there by accident.

Playwright's sync API runs its own event loop in this thread while it is started, and
pytest-asyncio can't run async tests while that loop exists. So Playwright is started per
test *module* (and stopped when the module is done), not per session as the
``pytest-playwright`` plugin does it, and the browser tests of a module run last.
"""

import asyncio
import contextlib
import logging
import os
import random
import shutil
import socket
import threading
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright
from playwright.sync_api import Error as PlaywrightError

from tg_contracts import ActionTriggered, Viewer
from tg_manager.manager import Manager, ManagerSettings, UiLogHandler
from tg_manager.web import WebServer
from tg_overlay import OverlayService, OverlaySettings
from tg_runtime import InMemoryBus, LoadedFeature, Supervisor, discover_features
from tg_runtime.testing import (
    TIMEOUT_S,
    BackgroundLoop,
    RunningOverlay,
    RunningSystem,
    ShowOverlay,
    StartSystem,
)

MISSING_BROWSER = (
    "Chromium for Playwright isn't installed: run `uv run playwright install chromium`"
)
UNSAFE_PORTS = (
    *(1719, 1720, 1723, 2049, 3659, 4045, 4190, 5060, 5061, 6000, 6566),
    *(6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080),
)
"""Chromium refuses to open these, as other protocols use them. With port 0, a server can get one
of them where the system gives out low numbers, too (a setting of Windows)."""
ALLOW_ALL_PORTS = f"--explicitly-allowed-ports={','.join(map(str, UNSAFE_PORTS))}"

expect.set_options(timeout=15_000)  # only against hangs: with several browsers a page can be slow


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Async tests can't run any more once a module has started Playwright."""
    modules = {path: number for number, path in enumerate(dict.fromkeys(i.path for i in items))}
    items.sort(key=lambda i: (modules[i.path], i.get_closest_marker("browser") is not None))


# --- pages ---------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        try:
            launched = playwright.chromium.launch(args=[ALLOW_ALL_PORTS])
        except PlaywrightError as error:
            if "Executable doesn't exist" in str(error):
                if os.environ.get("CI"):
                    pytest.fail(MISSING_BROWSER)
                pytest.skip(MISSING_BROWSER)
            raise
        yield launched
        launched.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    """A fresh browser context (no cookies from other tests) with one page."""
    context = browser.new_context()
    yield context.new_page()
    context.close()


# --- ports ---------------------------------------------------------------------------------


@pytest.fixture
def own_port() -> int:
    """For a server that goes away and comes back at the same address. Otherwise use port 0."""
    return _own_port()


def _own_port() -> int:
    """A free port that nobody else should get in the meantime: by default, the system gives
    port 0 only numbers above this range (Linux from 32768, Windows from 49152). Where it was set
    to give out all of them, it is only very unlikely."""
    while True:
        port = random.randrange(20_000, 32_000)
        with contextlib.suppress(OSError), socket.create_server(("127.0.0.1", port)):
            return port


# --- the overlay ---------------------------------------------------------------------------


@pytest.fixture
def show_overlay() -> Iterator[ShowOverlay]:
    """Starts the overlay service alone, in a thread of its own."""
    started: list[Callable[[], None]] = []

    def start(feature: LoadedFeature[Any]) -> RunningOverlay:
        bus = InMemoryBus()
        service = OverlayService(bus, [feature], OverlaySettings(port=0))
        supervisor = Supervisor(bus)
        supervisor.add(service)
        loop = BackgroundLoop()

        def stop() -> None:
            loop.do(supervisor.stop_all())
            loop.close()

        started.append(stop)

        async def run() -> None:
            await supervisor.start("overlay")
            await service.listening.wait()

        loop.do(run())
        return RunningOverlay(f"http://127.0.0.1:{service.bound_port}/", bus, loop)

    yield start
    for stop in started:
        stop()


# --- a whole system ------------------------------------------------------------------------


@pytest.fixture
def start_system(tmp_path: Path) -> Iterator[StartSystem]:
    """Starts a system with the manager's pages, in a thread of its own."""
    started: list[Callable[[], None]] = []

    def start(
        features: Mapping[str, str],
        *,
        demo_files: bool = True,
        set_up: bool = True,
        keep_player_port: bool = False,
    ) -> RunningSystem:
        config, data = tmp_path / "config", tmp_path / "data"
        _write_config(config, data, features, set_up=set_up, keep_player_port=keep_player_port)
        if demo_files:
            _copy_demo_files(features, data)
        system, stop = _run_system(config, data)
        started.append(stop)
        return system

    yield start
    for stop in started:
        stop()


def _write_config(
    config: Path,
    data: Path,
    features: Mapping[str, str],
    *,
    set_up: bool,
    keep_player_port: bool,
) -> None:
    port = _own_port() if keep_player_port else 0
    enabled = ", ".join(f'"{key}"' for key in features)
    folder = data.as_posix()
    scenarios = (
        'fallback = "all"\n[scenarios.all]\nactions = ["*"]\n'
        if set_up
        else '[scenarios.lobby]\nscenes = ["Just Chatting"]\nactions = ["*"]\n'
    )
    files = {
        "app": f'[features]\nenabled = [{enabled}]\n[storage]\ndata_dir = "{folder}"\n',
        "overlay": "port = 0\n",
        "web": f'port = {port}\ndev_login = true\nadmins = ["dev-tester"]\n',
        "obs": "enabled = false\nport = 4455\n",
        "scenarios": scenarios,
        "twitch": f'token_file = "{folder}/token.json"\nstate_file = "{folder}/twitch.sqlite3"\n',
        **{f"features/{key}": text for key, text in features.items() if text},
    }
    (config / "features").mkdir(parents=True)
    for name, text in files.items():
        (config / f"{name}.toml").write_text(text, encoding="utf-8")
    data.mkdir()
    if set_up:
        (data / "setup.json").write_text("{}", encoding="utf-8")


def _copy_demo_files(features: Mapping[str, str], data: Path) -> None:
    installed = discover_features()
    for key in features:
        demo = installed[key].demo
        if demo is not None and demo.files is not None:
            shutil.copytree(demo.files, data / key)


def _run_system(config: Path, data: Path) -> tuple[RunningSystem, Callable[[], None]]:
    """The running system, and the function that stops it."""
    ready = threading.Event()
    running: list[tuple[RunningSystem, Callable[[], None]]] = []
    failed: list[BaseException] = []

    async def main() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        manager = Manager(config, ManagerSettings(port=0), environ={})
        ui_log = UiLogHandler(manager, loop)  # as the CLI does
        logging.getLogger().addHandler(ui_log)
        await manager.start_system()
        web = WebServer(manager)
        async with web.running():
            assert manager.system is not None, manager.config_error
            player = manager.system.game.web
            assert player is not None
            overlay = manager.system.overlay
            # The services bind them while starting; there is no event to wait for.
            while player.bound_port is None or overlay.bound_port is None:  # noqa: ASYNC110
                await asyncio.sleep(0.05)

            def trigger(action: str, name: str) -> None:
                assert manager.system is not None
                event = ActionTriggered(
                    action=action,
                    viewer=Viewer(id=f"dev-{name}", login=name.lower(), display_name=name),
                    source="dev",
                )
                publishing = manager.system.bus.publish(event)
                asyncio.run_coroutine_threadsafe(publishing, loop).result(TIMEOUT_S)

            system = RunningSystem(
                manager_url=f"http://127.0.0.1:{web.bound_port}",
                # At localhost, like the links to it: a login belongs to one host name.
                player_url=f"http://localhost:{player.bound_port}",
                overlay_url=f"http://127.0.0.1:{overlay.bound_port}",
                config=config,
                data=data,
                trigger=trigger,
            )

            def ask_to_stop() -> None:
                loop.call_soon_threadsafe(stop.set)

            running.append((system, ask_to_stop))
            ready.set()
            await stop.wait()
        await manager.stop_system("test")
        logging.getLogger().removeHandler(ui_log)

    def run() -> None:
        try:
            asyncio.run(main())
        except BaseException as error:
            failed.append(error)
            ready.set()

    thread = threading.Thread(target=run, name="live-system", daemon=True)
    thread.start()
    assert ready.wait(TIMEOUT_S), "the system didn't start"
    if failed:
        raise AssertionError("the system didn't start") from failed[0]
    [(system, ask_to_stop)] = running

    def stop_and_wait() -> None:
        ask_to_stop()
        thread.join(TIMEOUT_S)

    return system, stop_and_wait
