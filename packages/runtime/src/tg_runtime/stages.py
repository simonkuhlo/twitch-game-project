"""Stages: who may show something big now.

Every feature overlay belongs to a stage (``stage`` in ``[overlays.<name>]``). A feature books it
before it shows something, so that features which know nothing about each other take turns::

    async with ctx.stage("fights", "Duel: Ann against Bob"):
        ...  # it is this feature's turn until the block ends

One show at a time per stage, first come, first served. Shows on different stages may overlap;
which overlays share a stage is up to the streamer, who knows where the sources are.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from tg_contracts import StageChanged, StageShow
from tg_runtime.bus import EventBus

logger = logging.getLogger(__name__)

DEFAULT_STAGE = "main"


class StageBusyError(Exception):
    """The stage didn't get free within ``max_wait``."""


class ShowCancelledError(Exception):
    """The streamer ended the show. Raised where the show's block ends, after its cleanup."""


@dataclass(eq=False)
class _Booking:
    overlay: str
    title: str
    task: asyncio.Task[object]
    show: str = field(default_factory=lambda: uuid4().hex)
    since: datetime = field(default_factory=lambda: datetime.now(UTC))
    turn: asyncio.Event = field(default_factory=asyncio.Event)
    cancelled: bool = False

    def as_message(self) -> StageShow:
        return StageShow(show=self.show, overlay=self.overlay, title=self.title, since=self.since)


class Stages:
    """All stages of the game. Owned by the game host; features use ``FeatureContext.stage``."""

    def __init__(self, bus: EventBus, stage_of: Mapping[str, str]) -> None:
        """``stage_of``: overlay (``<feature>.<name>``) → its stage."""
        self._bus = bus
        self._stage_of = dict(stage_of)
        self._bookings: dict[str, list[_Booking]] = {name: [] for name in stage_of.values()}
        """Per stage in the order they came: the first one has the stage."""
        self._changed: set[str] = set()
        self._announcer: asyncio.Task[None] | None = None

    def is_busy(self, overlay: str) -> bool:
        """Whether a show on ``overlay`` would have to wait now."""
        return bool(self._bookings[self._stage_of[overlay]])

    @asynccontextmanager
    async def book(
        self, overlay: str, title: str, *, max_wait: float | None = None
    ) -> AsyncGenerator[None]:
        """Wait for the turn and keep the stage while the block runs.

        ``title`` tells the streamer what it is. Raises :class:`StageBusyError` if the stage
        isn't free after ``max_wait`` seconds (0: right now), and :class:`ShowCancelledError` if
        the streamer ended the show; the block itself sees a normal cancellation then.
        """
        stage = self._stage_of[overlay]
        task = asyncio.current_task()
        assert task is not None
        for name, bookings in self._bookings.items():
            if any(b.task is task for b in bookings):
                # Waiting for itself, or two shows waiting for each other, would never end.
                raise RuntimeError(f"This show already has the stage {name!r}: book only once")
        booking = _Booking(overlay, title, task)
        self._bookings[stage].append(booking)
        self._next(stage)
        others = task.cancelling()  # like asyncio.timeout(): tells our cancellation from theirs
        ended_by_us = False
        try:
            try:
                await self._wait(booking, stage, max_wait)
                yield
            finally:
                # Before anything is awaited: a cancellation that comes too late for the block
                # must not hit whatever the task does next.
                if booking.cancelled:
                    ended_by_us = task.uncancel() <= others
        except asyncio.CancelledError:
            if ended_by_us:
                raise ShowCancelledError(f"{title!r} was cancelled") from None
            raise
        else:
            if ended_by_us:
                raise ShowCancelledError(f"{title!r} was cancelled")
        finally:
            self._bookings[stage].remove(booking)
            self._next(stage)

    async def _wait(self, booking: _Booking, stage: str, max_wait: float | None) -> None:
        if booking.turn.is_set():
            return
        try:
            async with asyncio.timeout(max_wait):
                await booking.turn.wait()
        except TimeoutError:
            raise StageBusyError(f"The stage {stage!r} isn't free") from None

    def _next(self, stage: str) -> None:
        """Give the stage to the first booking, and tell everybody."""
        bookings = self._bookings[stage]
        if bookings and not bookings[0].turn.is_set():
            bookings[0].since = datetime.now(UTC)
            bookings[0].turn.set()
        self.announce([stage])

    def cancel(self, stage: str, show: str) -> bool:
        """End a show that is on the stage. ``False`` if it isn't there (any more)."""
        bookings = self._bookings.get(stage, [])
        if not bookings or bookings[0].show != show or bookings[0].cancelled:
            return False
        logger.info("Cancelling %r on the stage %r", bookings[0].title, stage)
        self._cancel(bookings[0])
        return True

    @staticmethod
    def _cancel(booking: _Booking) -> None:
        booking.cancelled = True
        booking.task.cancel()

    def close(self) -> None:
        """Cancel every show, also those that wait: the game stops."""
        for bookings in self._bookings.values():
            for booking in bookings:
                if not booking.cancelled:
                    self._cancel(booking)

    # --- telling others ----------------------------------------------------------------------

    def announce(self, stages: Iterable[str] | None = None) -> None:
        """Publish who has the stages (all of them if omitted), in the background: a show must
        neither wait for that nor be disturbed by it."""
        self._changed.update(self._bookings if stages is None else stages)
        if self._announcer is None or self._announcer.done():
            self._announcer = asyncio.create_task(self._announce(), name="stages")

    async def _announce(self) -> None:
        while self._changed:
            stage = self._changed.pop()
            shows = [booking.as_message() for booking in self._bookings[stage]]
            await self._bus.publish(
                StageChanged(
                    stage=stage, running=shows[0] if shows else None, waiting=tuple(shows[1:])
                )
            )

    async def settled(self) -> None:
        """Wait until everything has been published."""
        while self._announcer is not None and not self._announcer.done():
            await asyncio.shield(self._announcer)
