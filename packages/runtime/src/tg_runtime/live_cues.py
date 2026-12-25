"""Live cues: things in the overlay that change while they are shown, until they are ended.

:class:`LiveCue` is the side that has something to show. It keeps the current state, so an
overlay that starts later (or again) can ask for it. The overlay's pages draw it with a script
of the feature (``[live_cues.<name>]``).

:class:`Stopwatch` is a clock that can be paused, for cues that show something that goes along
with time. The pages follow it on their own (the kit's ``cue-clock.js``), so it only has to be
sent when it is paused or goes on, and along with updates to keep it exact.
"""

import time
from collections.abc import Callable, Mapping, Sequence
from uuid import uuid4

from pydantic import JsonValue

from tg_contracts import CueClock, LiveCueEnded, LiveCuesRequested, LiveCueStarted, LiveCueUpdated
from tg_runtime.bus import EventBus, Subscription


def merge_patch(
    state: Mapping[str, JsonValue], changes: Mapping[str, JsonValue]
) -> dict[str, JsonValue]:
    """``state`` with ``changes``, as a JSON merge patch (RFC 7396): tables are merged key by
    key, ``None`` removes a key, everything else (lists too) is replaced."""
    merged = dict(state)
    for key, value in changes.items():
        if value is None:
            merged.pop(key, None)
        elif isinstance(value, dict):
            old = merged.get(key)
            merged[key] = merge_patch(old if isinstance(old, dict) else {}, value)
        else:
            merged[key] = value
    return merged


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

    def clock(self) -> CueClock:
        """What it shows now, to send along with a live cue."""
        return CueClock(time=self.time, running=self.running)


class RunningClock:
    """A :class:`~tg_contracts.CueClock` as it was received, and what it shows by now."""

    def __init__(self, clock: CueClock) -> None:
        self._clock = clock
        self._received = time.monotonic()

    def now(self) -> CueClock:
        if not self._clock.running:
            return self._clock
        return CueClock(time=self._clock.time + time.monotonic() - self._received, running=True)


class LiveCue:
    """One live cue on the overlay. Features get it from ``FeatureContext.start_live_cue``."""

    def __init__(
        self, bus: EventBus, cue: str, *, on_end: Callable[[LiveCue], None] | None = None
    ) -> None:
        """``cue`` is the fully qualified key: ``<feature>.<name>``."""
        self.id = uuid4().hex
        self.cue = cue
        self._bus = bus
        self._on_end = on_end
        self._state: dict[str, JsonValue] = {}
        self._clock: RunningClock | None = None
        self._subscription: Subscription | None = None
        """While it is shown."""

    @property
    def state(self) -> Mapping[str, JsonValue]:
        """What a page that opens now gets."""
        return self._state

    @property
    def ended(self) -> bool:
        return self._subscription is None

    async def start(self, state: Mapping[str, JsonValue], *, clock: CueClock | None = None) -> None:
        self._change(state, clock)
        self._subscription = self._bus.subscribe(LiveCuesRequested, self._on_requested)
        await self._bus.publish(self._started())

    async def update(
        self,
        changes: Mapping[str, JsonValue] | None = None,
        *,
        events: Sequence[Mapping[str, JsonValue]] = (),
        clock: CueClock | None = None,
    ) -> None:
        """Change the state (see :func:`merge_patch`) and tell the pages what happened.

        ``events`` are for effects, e.g. a hit: only pages that are open now get them, nobody
        keeps them. Whatever a page needs to show the cue later belongs in the state, which
        should not grow with time. Does nothing once the cue has ended.
        """
        if self.ended:
            return
        self._change(changes or {}, clock)
        await self._bus.publish(
            LiveCueUpdated(
                live_cue=self.id,
                changes=dict(changes or {}),
                events=tuple(dict(event) for event in events),
                clock=clock,
            )
        )

    async def end(self, changes: Mapping[str, JsonValue] | None = None) -> None:
        """Remove it from the overlay; its script may show an ending first, e.g. with a result
        in ``changes``. Calling it twice is harmless."""
        if self._subscription is None:
            return
        self._subscription.cancel()
        self._subscription = None
        self._change(changes or {}, None)
        if self._on_end is not None:
            self._on_end(self)
        await self._bus.publish(LiveCueEnded(live_cue=self.id, changes=dict(changes or {})))

    def _change(self, changes: Mapping[str, JsonValue], clock: CueClock | None) -> None:
        self._state = merge_patch(self._state, changes)
        if clock is not None:
            self._clock = RunningClock(clock)

    def _started(self) -> LiveCueStarted:
        clock = None if self._clock is None else self._clock.now()
        return LiveCueStarted(live_cue=self.id, cue=self.cue, state=self._state, clock=clock)

    async def _on_requested(self, _: LiveCuesRequested) -> None:
        if not self.ended:
            await self._bus.publish(self._started())
