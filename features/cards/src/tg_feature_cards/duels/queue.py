"""The replay queue: fought duels play one after another in the overlay.

The queue itself is the stage (``ctx.stage``): every replay books it at once, so replays, boss
fights and what other features show there take turns in the order they came.
"""

import asyncio
import logging
from dataclasses import dataclass

from tg_feature_cards.combat_overlay import replay as replays
from tg_feature_cards.combat_overlay.show import OVERLAY
from tg_feature_cards.replies import Replies
from tg_feature_cards.settings import CardsSettings
from tg_runtime import FeatureContext, ShowCancelledError

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class Replay:
    """A fought duel waiting for its turn in the overlay.

    ``starting`` / ``result`` are chat messages around the replay; leave them out for a
    silent preview (admin simulator).
    """

    title: str
    """What the manager calls it on the stage."""
    fight: replays.FightReplay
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
        self._replays = 0
        """That play or wait."""
        self.previews_allowed = True
        """Not during a boss fight: nobody could tell when they would play."""

    @property
    def full(self) -> bool:
        """No further duel may start: ``max_waiting`` replays wait while one plays."""
        return self._replays > self._max_waiting

    def add(self, replay: Replay) -> None:
        """Queue ``replay``, also when :attr:`full`: a duel that was fought is always shown."""
        self._replays += 1
        self._ctx.spawn(self._take_turn(replay), name="duel_replay")

    async def add_preview(self, *, title: str, fight: replays.FightReplay) -> None:
        """Queue a silent replay: overlay only, no chat. Raises :class:`ArenaFull`."""
        if not self.previews_allowed:
            raise ArenaFull("A boss fight is going on. Try again when it is over.")
        if self.full:
            raise ArenaFull("The arena is full. Try again when the current replay is done.")
        self.add(Replay(title=title, fight=fight))

    async def _take_turn(self, replay: Replay) -> None:
        try:
            async with self._ctx.stage(OVERLAY, replay.title):
                await self._play(replay)
        except ShowCancelledError:
            logger.info("%r was cancelled", replay.title)
        finally:
            self._replays -= 1
        if replay.result is not None:
            await self._chat.say(replay.result)

    async def _play(self, replay: Replay) -> None:
        if replay.starting is not None:
            await self._chat.say(replay.starting)
        await replays.play(self._ctx, replay.fight)
        # The page is a little behind, and lets it fade.
        buffer_ms = self._ctx.feature.config.overlays[OVERLAY].buffer_ms
        fade_ms = self._ctx.settings.duels.replay.fade_ms
        await asyncio.sleep((buffer_ms + fade_ms) / 1000)
