"""The ``tgame`` command.

tgame check   validate the configuration and list features and actions
tgame run     run the system until Ctrl+C
tgame dev     run the system with a console for triggering actions by hand
"""

import argparse
import asyncio
import contextlib
import logging
import sys
import threading
from pathlib import Path

from tg_contracts import ActionTriggered, Command, SceneChanged, SendChatMessage, Viewer
from tg_manager.system import System, build_system
from tg_runtime import ConfigError, run_forever

logger = logging.getLogger("tgame")

DEV_HELP = """\
Commands:
  <action> [viewer] [input...]   trigger an action, e.g. "looter.open_chest alice"
                                 (a unique suffix like "open_chest" works too)
  scene <name...>                pretend OBS switched to scene <name>
  status                         show the active scenario and its actions
  actions                        list all enabled actions
  help                           show this help
  quit                           stop everything (Ctrl+C works too)"""


def main() -> None:
    parser = argparse.ArgumentParser(prog="tgame", description="Twitch game system")
    parser.add_argument("command", choices=["check", "run", "dev"])
    parser.add_argument("--config", type=Path, default=Path("config"), help="config directory")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    try:
        system = build_system(args.config)
    except ConfigError as error:
        print(error, file=sys.stderr)
        sys.exit(2)

    if args.command == "check":
        _print_summary(system)
        return
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_serve(system, dev_console=args.command == "dev"))


def _print_summary(system: System) -> None:
    print("Configuration OK")
    print(f"Features: {', '.join(f.key for f in system.features) or 'none'}")
    print(f"Actions:  {', '.join(system.actions) or 'none'}")
    print(f"Scenarios: {', '.join(system.scenarios.names) or 'none'}")
    print(f"Services: {', '.join(system.supervisor.names)}")


async def _serve(system: System, *, dev_console: bool) -> None:
    await system.supervisor.start_all()
    try:
        if dev_console:
            await _dev_console(system)
        else:
            await run_forever()
    finally:
        await system.supervisor.stop_all()


async def _dev_console(system: System) -> None:
    lines = _stdin_lines()

    async def show_chat(command: Command) -> None:
        # Observe (not handle) chat messages, so they are visible even without Twitch.
        if isinstance(command, SendChatMessage):
            print(f"[chat] {command.text}")

    system.bus.subscribe(Command, show_chat)
    await asyncio.sleep(0.5)  # let startup logs print before the prompt
    print(DEV_HELP)
    while True:
        print("> ", end="", flush=True)
        line = await lines.get()
        if line is None:
            return
        words = line.split()
        match words:
            case []:
                continue
            case ["quit" | "exit"]:
                return
            case ["help"]:
                print(DEV_HELP)
            case ["actions"]:
                print("\n".join(system.actions) or "No actions enabled")
            case ["status"]:
                _print_status(system)
            case ["scene", *name] if name:
                await system.bus.publish(SceneChanged(scene=" ".join(name)))
                _print_status(system)
            case _:
                await _trigger(system, words[0], words[1:])


def _print_status(system: System) -> None:
    scenario = system.game.scenario
    if scenario is None:
        print("No active scenario: no actions available. Use 'scene <name>' or switch in OBS.")
    else:
        print(f"Scenario {scenario.name!r}: {', '.join(scenario.actions) or 'no actions'}")


async def _trigger(system: System, action: str, rest: list[str]) -> None:
    matches = [key for key in system.actions if key == action or key.endswith(f".{action}")]
    if len(matches) != 1:
        print(f"No unique action matches {action!r}. Try 'actions'.")
        return
    login = rest[0] if rest else "dev_viewer"
    await system.bus.publish(
        ActionTriggered(
            action=matches[0],
            viewer=Viewer(id=f"dev-{login}", login=login.lower(), display_name=login),
            source="dev",
            user_input=" ".join(rest[1:]) or None,
        )
    )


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
