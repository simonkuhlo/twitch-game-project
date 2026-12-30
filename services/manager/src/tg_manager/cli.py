"""The ``tgame`` command.

tgame check   validate the configuration and list features and actions
tgame [run]   start the manager (web UI), which runs the system, until Ctrl+C
tgame dev     like run, plus a console for triggering actions by hand
tgame sandbox start a second, harmless instance (see tg_manager.sandbox)
tgame config  export and import settings files (see tg_manager.config_cli)
"""

import argparse
import asyncio
import contextlib
import io
import logging
import re
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path
from typing import TextIO

from tg_contracts import ActionTriggered, Command, SceneChanged, SendChatMessage, Viewer
from tg_manager import logs
from tg_manager.config_cli import config_parser, run_config
from tg_manager.manager import Manager, ManagerSettings, UiLogHandler
from tg_manager.sandbox import prepare_sandbox
from tg_manager.system import System, build_system
from tg_manager.version import tgame_version
from tg_manager.web import WebServer
from tg_overlay import Countdown, Demo
from tg_runtime import ConfigError, ConfigStore, local_url, run_forever

logger = logging.getLogger("tgame")

COUNTDOWN_SECONDS = 30
DEMO_SECONDS = 10
MAX_COUNTDOWN_SECONDS = 86_400

DEV_HELP = """\
Commands:
  <action> [viewer] [key=value...] [input...]
                                 trigger an action, e.g. "<feature>.<name> alice key=value"
                                 (its name alone works too if it is unique; without
                                 key=value, the args of the action's first trigger are used)
  scene <name...>                pretend OBS switched to scene <name>
  countdown [seconds]            show a countdown in the overlay (the test for live cues)
  countdown pause|continue|end   pause it, let it go on, or remove it
  demo [seconds]                 show a countdown on the demo overlay, /o/overlay/demo (the
                                 test for feature overlays); several take turns
  demo pause|continue|end        pause the one that is shown, let it go on, or end it
  status                         show the active scenario and its actions
  actions                        list all enabled actions
  help                           show this help
  quit                           stop everything (Ctrl+C works too)"""


def main() -> None:
    parser = argparse.ArgumentParser(prog="tgame", description="Twitch game system")
    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        choices=["check", "run", "dev", "sandbox", "config"],
    )
    parser.add_argument("--config", type=Path, default=Path("config"), help="config directory")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    parser.add_argument("--version", action="store_true", help="show the version and exit")
    args, rest = parser.parse_known_args()

    safe_console(sys.stdout, sys.stderr)
    if args.version:
        print(f"tgame {tgame_version()}")
        return
    if args.command == "config":
        # Its own parser; --config may come before or after the action. The parent's
        # default is SUPPRESS so a value given before ``config`` is kept.
        config_option = argparse.ArgumentParser(add_help=False)
        config_option.add_argument(
            "--config", type=Path, default=argparse.SUPPRESS, help="config directory"
        )
        config_args = config_parser(config_option).parse_args(rest, namespace=args)
        sys.exit(run_config(config_args))
    if args.command == "sandbox":
        options = argparse.ArgumentParser(prog="tgame sandbox")
        options.add_argument(
            "--real-data",
            action="store_true",
            help="start with your settings and a copy of the features' data, not the demo data",
        )
        real_data: bool = options.parse_args(rest).real_data
        sys.exit(run_sandbox(args.config, real_data=real_data, verbose=args.verbose))
    if rest:
        parser.error(f"unrecognized arguments: {' '.join(rest)}")
    logs.setup_console(verbose=args.verbose)
    try:
        if args.command == "check":
            _print_summary(build_system(args.config))
            return
        # Only the manager's own settings must be valid to start: the rest can be fixed
        # in the UI, so an invalid system config is reported there instead of exiting.
        settings = ConfigStore(args.config).load("manager", ManagerSettings)
    except ConfigError as error:
        print(error, file=sys.stderr)
        sys.exit(2)
    logs.apply_settings(settings.log, verbose=args.verbose)

    sys.exit(_run(Manager(args.config, settings), dev_console=args.command == "dev"))


def _run(manager: Manager, *, dev_console: bool = False) -> int:
    """Serve until Ctrl+C. Returns the exit code."""
    settings = manager.settings
    try:
        with contextlib.suppress(KeyboardInterrupt):
            asyncio.run(serve(manager, dev_console=dev_console))
    except OSError as error:  # e.g. the UI port is taken
        print(f"Can't start the manager UI on {settings.host}:{settings.port}: {error}")
        return 1
    return 0


def run_sandbox(config_dir: Path, *, real_data: bool, verbose: bool = False) -> int:
    logs.setup_console(verbose=verbose)
    with tempfile.TemporaryDirectory(prefix="tgame-sandbox-", ignore_cleanup_errors=True) as temp:
        try:
            sandbox = asyncio.run(prepare_sandbox(Path(temp), config_dir, real_data=real_data))
        except ConfigError as error:
            print(error, file=sys.stderr)
            return 2
        except KeyboardInterrupt:
            return 0
        logs.apply_settings(sandbox.settings.log, verbose=verbose)
        return _run(sandbox.manager())


async def _sandbox_pages_ready(manager: Manager) -> None:
    """Wait until the services have their ports, or failed to get them."""
    system = manager.system
    if system is None or system.game.web is None:
        return
    player, overlay = system.game.web, system.overlay
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(SANDBOX_START_TIMEOUT_S):
            # The services bind them after they report that they are running; there is no event.
            while not ((player.bound_port and overlay.bound_port) or _failed(system)):  # noqa: ASYNC110
                await asyncio.sleep(0.05)


SANDBOX_START_TIMEOUT_S = 20


def _failed(system: System) -> list[str]:
    supervisor = system.supervisor
    return [name for name in supervisor.names if supervisor.state(name) == "failed"]


def _print_sandbox(manager: Manager, web: WebServer) -> None:
    pages = {ui.name: ui.url for ui in manager.snapshot().web_uis}
    port = web.bound_port or manager.settings.port
    pages["Manager"] = local_url(manager.settings.host, port)
    print("\nSandbox: a second instance with its own data, without Twitch and OBS.")
    for name, url in pages.items():
        print(f"  {name + ':':<13} {url}")
    if (player := pages.get("Player page")) is not None:
        admin = manager.settings.sandbox.admin
        print(f'  {"Admin area:":<13} {player}admin  (click "Continue as {admin}")')
    if manager.system is None:
        print("  The configuration is invalid, so nothing was started (see above).")
    elif failed := _failed(manager.system):
        print(f"  Didn't start: {', '.join(failed)} (see above; is a port taken?)")
    print("Ctrl+C stops it and deletes its data.\n", flush=True)


def _print_summary(system: System) -> None:
    print("Configuration OK")
    print(f"Version:  {tgame_version()}")
    print(f"Features: {', '.join(f.key for f in system.features) or 'none'}")
    print(f"Actions:  {', '.join(system.actions) or 'none'}")
    print(f"Scenarios: {', '.join(system.scenarios.names) or 'none'}")
    print(f"Services: {', '.join(system.supervisor.names)}")
    web = system.game.web
    if web is None:
        print("Player page: off")
    else:
        print(f"Player page: {web.local_url}")


async def serve(manager: Manager, *, dev_console: bool) -> None:
    # Log lines also go to the UI. Removed again at the end, so tests can run this twice.
    ui_log = UiLogHandler(manager, asyncio.get_running_loop())
    logging.getLogger().addHandler(ui_log)
    logger.info("tgame %s", tgame_version())
    try:
        web = WebServer(manager)
        async with web.running():
            reason = "unknown"
            try:
                reason = await _run_until_quit(manager, web, dev_console=dev_console)
            except asyncio.CancelledError:  # how asyncio.run() passes on Ctrl+C
                reason = "Ctrl+C"
                raise
            except Exception as error:
                reason = f"{type(error).__name__}: {error}"
                raise
            finally:
                await manager.stop_system(reason)
    finally:
        logging.getLogger().removeHandler(ui_log)


async def _run_until_quit(manager: Manager, web: WebServer, *, dev_console: bool) -> str:
    """Start the system and wait. Returns why to stop; Ctrl+C cancels it instead."""
    if manager.settings.autostart:
        await manager.start_system()
    else:
        manager.build()  # so the UI lists the services and shows config errors
    if manager.sandbox:
        await _sandbox_pages_ready(manager)
        _print_sandbox(manager, web)
    if dev_console:
        return await _dev_console(manager)
    if wants_browser(manager):
        url = local_url(manager.settings.host, web.bound_port or manager.settings.port)
        # In a thread: it may wait for the browser to start.
        await asyncio.to_thread(webbrowser.open, url)
    await run_forever()


def wants_browser(manager: Manager) -> bool:
    match manager.settings.open_browser:
        case "always":
            return True
        case "never":
            return False
        case "setup":
            return not manager.setup_finished


def safe_console(*streams: TextIO) -> None:
    """Never crash on characters the console can't show (e.g. emoji in chat texts or viewer
    names on a Windows code page, or when piped): print them as escapes instead."""
    for stream in streams:
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")


async def _dev_console(manager: Manager) -> str:
    """Run commands until one of them quits. Returns why it ended."""
    lines = _stdin_lines()

    async def show_chat(command: Command) -> None:
        # Observe (not handle) chat messages, so they are visible even without Twitch.
        if isinstance(command, SendChatMessage):
            print(f"[chat] {command.text}")

    manager.observe(Command, show_chat)  # also on systems rebuilt from the UI
    await asyncio.sleep(0.5)  # let startup logs print before the prompt
    print(DEV_HELP)
    while True:
        print("> ", end="", flush=True)
        line = await lines.get()
        if line is None:
            return "the dev console's input ended"
        words = line.split()
        match words:
            case []:
                continue
            case ["quit" | "exit" as command]:
                return f"{command} in the dev console"
            case ["help"]:
                print(DEV_HELP)
                continue
            case _:
                pass
        system = manager.system  # the UI may have rebuilt it since the last command
        if system is None:
            print("The system isn't built (invalid configuration?). See the manager UI.")
            continue
        match words:
            case ["actions"]:
                print("\n".join(system.actions) or "No actions enabled")
            case ["status"]:
                _print_status(system)
            case ["countdown", *rest]:
                await _countdown(system.overlay.countdown, rest)
            case ["demo", *rest]:
                await _demo(system.demo, rest)
            case ["scene", *name] if name:
                await system.bus.publish(SceneChanged(scene=" ".join(name)))
                _print_status(system)
            case _:
                await _trigger(system, words[0], words[1:])


async def _countdown(countdown: Countdown, words: list[str]) -> None:
    match words:
        case []:
            await countdown.start(COUNTDOWN_SECONDS)
        case ["pause"]:
            await countdown.pause()
        case ["continue"]:
            await countdown.resume()
        case ["end"]:
            await countdown.end()
        case [number] if number.isdecimal() and 0 < int(number) <= MAX_COUNTDOWN_SECONDS:
            await countdown.start(int(number))
        case _:
            print(f"Use 'countdown [1-{MAX_COUNTDOWN_SECONDS}]' or 'countdown pause|continue|end'.")


async def _demo(demo: Demo, words: list[str]) -> None:
    match words:
        case []:
            demo.start(DEMO_SECONDS)
        case ["pause"]:
            await demo.pause()
        case ["continue"]:
            await demo.resume()
        case ["end"]:
            demo.end()
        case [number] if number.isdecimal() and 0 < int(number) <= MAX_COUNTDOWN_SECONDS:
            demo.start(int(number))
        case _:
            print(f"Use 'demo [1-{MAX_COUNTDOWN_SECONDS}]' or 'demo pause|continue|end'.")


def _print_status(system: System) -> None:
    scenario = system.game.scenario
    if scenario is None:
        print("No active scenario: no actions available. Use 'scene <name>' or switch in OBS.")
    else:
        actions = ", ".join(system.game.available_actions) or "no actions"
        print(f"Scenario {scenario.name!r}: {actions}")


async def _trigger(system: System, action: str, rest: list[str]) -> None:
    matches = [key for key in system.actions if key == action or key.endswith(f".{action}")]
    if len(matches) != 1:
        print(f"No unique action matches {action!r}. Try 'actions'.")
        return
    action = matches[0]
    login = rest[0] if rest else "dev_viewer"
    words = rest[1:]
    args: dict[str, str] = {}
    while words and (arg := ARG.fullmatch(words[0])):
        args[arg["key"]] = arg["value"]
        words = words[1:]
    if not args:
        args = _first_trigger_args(system, action)
    await system.bus.publish(
        ActionTriggered(
            action=action,
            viewer=Viewer(id=f"dev-{login}", login=login.lower(), display_name=login),
            source="dev",
            user_input=" ".join(words) or None,
            args=args,
        )
    )


ARG = re.compile(r"(?P<key>[A-Za-z_]\w*)=(?P<value>\S+)")
"""A trigger argument typed in the dev console, e.g. ``pack=starter``."""


def _first_trigger_args(system: System, action: str) -> dict[str, str]:
    for feature in system.features:
        config = feature.enabled_actions.get(action)
        if config is not None and config.triggers:
            return dict(config.triggers[0].args)
    return {}


def _stdin_lines() -> asyncio.Queue[str | None]:
    """Read stdin in a daemon thread, so a blocking read never prevents shutdown."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[str | None] = asyncio.Queue()

    def read() -> None:
        for line in sys.stdin:
            loop.call_soon_threadsafe(queue.put_nowait, line)
        loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=read, name="stdin", daemon=True).start()
    return queue
