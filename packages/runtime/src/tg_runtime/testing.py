"""What tests get from the fixtures in the repository's root ``conftest.py``.

Features must not import services, also not in tests. The fixtures ``show_overlay`` and
``start_system`` run the real services for them; the types are here, where everybody may import
them. Nothing in the running game uses this module.
"""

import asyncio
import threading
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from tg_runtime.bus import EventBus
from tg_runtime.features import LoadedFeature

TIMEOUT_S = 20


class BackgroundLoop:
    """An event loop in a thread of its own, for tests that aren't ``async`` themselves (browser
    tests can't be: Playwright's sync API occupies the test's thread)."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()

    def do[T](self, what: Coroutine[Any, Any, T]) -> T:
        """Run it over there and wait for the result."""
        return asyncio.run_coroutine_threadsafe(what, self._loop).result(TIMEOUT_S)

    def close(self) -> None:
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(TIMEOUT_S)
        self._loop.close()


@dataclass(frozen=True)
class RunningOverlay:
    """The overlay service without the rest of the system."""

    url: str
    bus: EventBus
    """Cues published here are shown. Use it only inside :attr:`loop`."""
    loop: BackgroundLoop


type ShowOverlay = Callable[[LoadedFeature[Any]], RunningOverlay]
"""The fixture ``show_overlay``: starts the overlay with the cues of a feature."""


@dataclass(frozen=True)
class RunningSystem:
    """A whole system with the manager, on free ports and with its own config and data."""

    manager_url: str
    player_url: str
    overlay_url: str
    config: Path
    data: Path
    trigger: Callable[[str, str], None]
    """``trigger("<feature>.<action>", "<viewer>")``, like the console of ``tgame dev``."""


class StartSystem(Protocol):
    """The fixture ``start_system``. OBS and Twitch are off, everybody can use the dev login, and
    ``dev-tester`` is an admin."""

    def __call__(
        self,
        features: Mapping[str, str],
        *,
        demo_files: bool = True,
        set_up: bool = True,
        keep_player_port: bool = False,
    ) -> RunningSystem:
        """``features``: the enabled ones, each with the text of its config file.

        ``demo_files``: they find the files of their demo (:attr:`FeatureDemo.files
        <tg_runtime.features.FeatureDemo.files>`) in their data folder.
        ``set_up``: ``False`` if the guided setup was never finished and no scene is active.
        ``keep_player_port``: the player page keeps its address over restarts, like it does
        outside of tests; otherwise it gets a new port each time.
        """
        ...
