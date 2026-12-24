"""The replay queue: fought duels play one after another in the overlay."""

import asyncio
from dataclasses import dataclass

from pydantic import JsonValue

from tg_feature_cards.duels.chat import DuelChat
from tg_feature_cards.settings import CardsSettings
from tg_runtime import FeatureContext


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
        self, ctx: FeatureContext[CardsSettings], chat: DuelChat, *, max_waiting: int
    ) -> None:
        self._ctx = ctx
        self._chat = chat
        self._max_waiting = max_waiting
        self._queue: asyncio.Queue[Replay] = asyncio.Queue()
        self._playing = False
        self._worker: asyncio.Task[None] | None = None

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
        if self.full:
            raise ArenaFull("The arena is full. Try again when the current replay is done.")
        self.add(Replay(cue=cue, duration_ms=duration_ms))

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
            finally:
                self._playing = False
