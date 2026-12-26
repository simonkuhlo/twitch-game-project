"""The replay queue: fought duels play one after another in the overlay."""

import asyncio
import logging
from dataclasses import dataclass

from pydantic import JsonValue

from tg_feature_cards.replies import Replies
from tg_feature_cards.settings import CardsSettings
from tg_runtime import FeatureContext

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class Replay:
    """A fought duel waiting for its turn in the overlay.

    ``starting`` / ``result`` are chat messages around the replay; leave them out for a
    silent preview (admin simulator) that only plays the overlay cue.
    """

    cue: dict[str, JsonValue]
    duration_ms: int
    starting: str | None = None
    result: str | None = None


class ArenaFull(Exception):
    """The duel replay queue can't take more replays now."""


class ReplayQueue:
    def __init__(
        self, ctx: FeatureContext[CardsSettings], chat: Replies, *, max_waiting: int
    ) -> None:
        self._ctx = ctx
        self._chat = chat
        self._max_waiting = max_waiting
        self._queue: asyncio.Queue[Replay] = asyncio.Queue()
        self._playing = False
        self._worker: asyncio.Task[None] | None = None
        self.previews_allowed = True
        """Not during a boss fight: they would play over it."""

    @property
    def full(self) -> bool:
        """No further duel may start: ``max_waiting`` replays wait while one plays."""
        return self._queue.qsize() + (1 if self._playing else 0) > self._max_waiting

    def add(self, replay: Replay) -> None:
        """Queue ``replay``, also when :attr:`full`: a duel that was fought is always shown."""
        self._queue.put_nowait(replay)
        if self._worker is None or self._worker.done():
            self._worker = self._ctx.spawn(self._play(), name="duel_replays")

    async def add_preview(self, *, cue: dict[str, JsonValue], duration_ms: int) -> None:
        """Queue a silent replay: overlay only, no chat. Raises :class:`ArenaFull`."""
        if not self.previews_allowed:
            raise ArenaFull("A boss fight is going on. Try again when it is over.")
        if self.full:
            raise ArenaFull("The arena is full. Try again when the current replay is done.")
        self.add(Replay(cue=cue, duration_ms=duration_ms))

    @property
    def empty(self) -> bool:
        """No replay plays or waits."""
        return self._queue.empty() and not self._playing

    async def _play(self) -> None:
        while True:
            replay = await self._queue.get()
            self._playing = True
            try:
                if replay.starting is not None:
                    await self._chat.say(replay.starting)
                await self._ctx.play_cue("duel", duration_ms=replay.duration_ms, **replay.cue)
                await asyncio.sleep(replay.duration_ms / 1000)
                if replay.result is not None:
                    await self._chat.say(replay.result)
            except Exception:  # the others still have their turn
                logger.exception("A duel replay failed")
            finally:
                self._playing = False
