"""Feature overlays: pages of their own that a feature draws on with a script.

:class:`Overlay` is the feature's side of one. It keeps the current state, so an overlay service
that starts later (or again) can ask for it. The script stays loaded on the page
(``[overlays.<name>]``) and is told about every change.
"""

from collections.abc import Mapping, Sequence
from uuid import uuid4

from pydantic import JsonValue

from tg_contracts import OverlayClock, OverlayReported, OverlaysRequested, OverlayUpdated
from tg_runtime.bus import EventBus, Subscription
from tg_runtime.clocks import RunningClock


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


class Overlay:
    """One feature overlay. Features get it from ``FeatureContext.overlay``."""

    def __init__(self, bus: EventBus, key: str) -> None:
        """``key`` is fully qualified: ``<feature>.<name>``."""
        self.key = key
        self._bus = bus
        self._run = uuid4().hex
        self._state: dict[str, JsonValue] = {}
        self._clock: RunningClock | None = None
        self._subscription: Subscription | None = bus.subscribe(OverlaysRequested, self._answer)

    @property
    def state(self) -> Mapping[str, JsonValue]:
        """What a page that opens now gets. Empty: nothing is shown."""
        return self._state

    async def show(
        self, state: Mapping[str, JsonValue], *, clock: OverlayClock | None = None
    ) -> None:
        """Show something new instead of whatever was there. ``clock``: for something that goes
        along with time (see :class:`~tg_runtime.clocks.Stopwatch`); it may start at 0 again.
        """
        self._run = uuid4().hex
        self._state = merge_patch({}, state)
        self._clock = None if clock is None else RunningClock(clock)
        await self._bus.publish(self._report())

    async def update(
        self,
        changes: Mapping[str, JsonValue] | None = None,
        *,
        events: Sequence[Mapping[str, JsonValue]] = (),
        clock: OverlayClock | None = None,
    ) -> None:
        """Change the state (see :func:`merge_patch`) and tell the pages
        what happened.

        ``events`` are for effects, e.g. a hit: only pages that are open now get them, nobody
        keeps them. Whatever a page needs to draw this later belongs in the state, which should
        not grow with time.
        """
        self._state = merge_patch(self._state, changes or {})
        if clock is not None:
            self._clock = RunningClock(clock)
        await self._bus.publish(
            OverlayUpdated(
                overlay=self.key,
                run=self._run,
                changes=dict(changes or {}),
                events=tuple(dict(event) for event in events),
                clock=clock,
            )
        )

    async def clear(self) -> None:
        """Show nothing any more. Harmless if nothing is shown."""
        if self._state:
            await self.show({})

    async def close(self) -> None:
        """Called when the feature stops: clears it and forgets it."""
        if self._subscription is None:
            return
        self._subscription.cancel()
        self._subscription = None
        await self.clear()

    def _report(self) -> OverlayReported:
        clock = None if self._clock is None else self._clock.now()
        return OverlayReported(overlay=self.key, run=self._run, state=self._state, clock=clock)

    async def _answer(self, _: OverlaysRequested) -> None:
        await self._bus.publish(self._report())
