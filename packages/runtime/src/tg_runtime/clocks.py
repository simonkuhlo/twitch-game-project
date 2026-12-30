"""Clocks for what an overlay shows along with time.

:class:`Stopwatch` can be paused. The pages follow it on their own (the kit's
``overlay-clock.js``), so it only has to be sent when it is paused or goes on, and along with
updates to keep it exact.
"""

import time
from collections.abc import Callable

from tg_contracts import OverlayClock


class Stopwatch:
    """Seconds that have passed, without the pauses. It runs from the start."""

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        """``now`` can be replaced in tests."""
        self._now = now
        self._before = 0.0
        """Seconds until the last pause."""
        self._since: float | None = now()
        """When it was started or went on; ``None``: paused."""

    @property
    def running(self) -> bool:
        return self._since is not None

    @property
    def time(self) -> float:
        return self._before + (0 if self._since is None else self._now() - self._since)

    def pause(self) -> None:
        self._before, self._since = self.time, None

    def resume(self) -> None:
        if self._since is None:
            self._since = self._now()

    def clock(self) -> OverlayClock:
        """What it shows now, to send along with an overlay."""
        return OverlayClock(time=self.time, running=self.running)


class RunningClock:
    """A :class:`~tg_contracts.OverlayClock` as it was received, and what it shows by now."""

    def __init__(self, clock: OverlayClock) -> None:
        self._clock = clock
        self._received = time.monotonic()

    def now(self) -> OverlayClock:
        if not self._clock.running:
            return self._clock
        return OverlayClock(time=self._clock.time + time.monotonic() - self._received, running=True)
