"""The overlay's own live cue: a countdown that can be paused.

It shows that live cues work without any feature, and is the smallest example of one:
start, update, a clock that pauses, end.
"""

import asyncio

from tg_contracts import CueClock
from tg_runtime import EventBus, LiveCue, Stopwatch


class Countdown:
    def __init__(self, bus: EventBus, cue: str) -> None:
        self._bus = bus
        self._key = cue
        self._cue: LiveCue | None = None
        self._watch = Stopwatch()
        self._seconds = 0.0
        self._timer: asyncio.Task[None] | None = None
        """Ends the cue; there is none while paused."""

    @property
    def shown(self) -> bool:
        return self._cue is not None

    async def start(self, seconds: float) -> None:
        """Count down from ``seconds``. Replaces a countdown that is still shown."""
        await self.end()
        self._seconds = seconds
        self._watch = Stopwatch()
        cue = self._cue = LiveCue(self._bus, self._key)
        self._run_timer()
        await cue.start({"seconds": seconds, "paused": False}, clock=self._watch.clock())

    async def pause(self) -> None:
        if self._cue is None or not self._watch.running:
            return
        self._watch.pause()
        self._stop_timer()
        await self._cue.update({"paused": True}, clock=self._watch.clock())

    async def resume(self) -> None:
        if self._cue is None or self._watch.running:
            return
        self._watch.resume()
        self._run_timer()
        await self._cue.update({"paused": False}, clock=self._watch.clock())

    async def end(self) -> None:
        self._stop_timer()
        cue, self._cue = self._cue, None
        if cue is not None:
            await cue.end()

    def _run_timer(self) -> None:
        self._timer = asyncio.create_task(self._end_at_zero(), name="overlay.countdown")

    def _stop_timer(self) -> None:
        timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()

    async def _end_at_zero(self) -> None:
        await asyncio.sleep(max(self._seconds - self._watch.time, 0))
        self._timer = None  # this task: ending must not cancel it
        if self._cue is not None:
            # Exactly zero, however late the timer was.
            await self._cue.update(clock=CueClock(time=self._seconds, running=False))
        await self.end()
