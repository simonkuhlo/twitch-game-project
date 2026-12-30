"""Duels on stream: challenges in chat, the fight, its replay in the overlay and stats.

1. ``!duel @bob`` challenges Bob; ``!duel`` alone, or the channel point reward, waits for
   anyone. If a fitting challenge waits already, the two are matched and fight at once.
2. ``!accept`` (or ``!decline``) answers a challenge. The fight is simulated right away, its
   result stored and consumables used up (one transaction).
3. The replay goes into a queue: replays play one after another in the overlay, and the
   result is posted in chat when its replay ends, so chat doesn't spoil the fight.
4. ``!duelstats`` and ``!leaderboard`` read the stored results.

While a boss fight is open or running there are no duels, see :class:`Duels`.

A redemption is fulfilled when its viewer gets a duel, and refunded in every other case: refused,
declined, replaced, nobody came in time, a boss fight opens, or the system stops.

This module only connects the parts: :mod:`.matchmaking` (1, 2), :mod:`.waiting` (challenges
nobody answered yet, and their refunds), :mod:`.fight` (2), :mod:`.queue` (3), :mod:`.stats` (4)
and :class:`~tg_feature_cards.replies.Replies` (what goes back to Twitch).
"""

import random
import time
from collections.abc import Callable

from tg_contracts import ServiceStateChanged
from tg_feature_cards.domain import Catalog
from tg_feature_cards.domain.combat import CombatRules
from tg_feature_cards.duels.fight import Fights, ReplayMaker
from tg_feature_cards.duels.matchmaking import Matchmaking
from tg_feature_cards.duels.queue import ReplayQueue
from tg_feature_cards.duels.settings import DuelSettings
from tg_feature_cards.duels.stats import StatsCommands
from tg_feature_cards.duels.waiting import WaitingChallenges
from tg_feature_cards.replies import Replies
from tg_feature_cards.settings import CardsSettings
from tg_runtime import FeatureContext, FeatureStorage

SWITCHED = ("duel", "accept_duel", "decline_duel")
"""The actions that make no sense while there are no duels. The stats stay."""


class Duels:
    """What the rest of the feature may do with duels."""

    def __init__(
        self,
        ctx: FeatureContext[CardsSettings],
        matchmaking: Matchmaking,
        waiting: WaitingChallenges,
        replays: ReplayQueue,
    ) -> None:
        self._ctx = ctx
        self._matchmaking = matchmaking
        self._waiting = waiting
        self.replays = replays

    async def pause(self) -> None:
        """No new duels until :meth:`resume`. Challenges that wait are cancelled and refunded;
        replays that wait still play. Applies before this waits for anything."""
        self._switch(on=False)
        await self._waiting.cancel_all()

    def resume(self) -> None:
        self._switch(on=True)

    def _switch(self, *, on: bool) -> None:
        self._matchmaking.paused = not on
        self.replays.previews_allowed = on
        for action in SWITCHED:
            self._ctx.switch_action(action, on=on)


def setup_duels(
    ctx: FeatureContext[CardsSettings],
    catalog: Catalog,
    combat: CombatRules,
    duels: DuelSettings,
    replay_of: ReplayMaker,
    storage: FeatureStorage,
    *,
    auto_equip: bool = True,
    clock: Callable[[], float] = time.monotonic,
    rng: random.Random | None = None,
) -> Duels:
    """Register the duel actions. ``replay_of`` makes the replay of a fight; ``clock`` and
    ``rng`` can be replaced in tests.

    Returns what boss fights need to pause duels, with the replay queue, so previews can play
    in turn with real duels.
    """
    chat = Replies(ctx)
    replays = ReplayQueue(ctx, chat, max_waiting=duels.max_waiting)
    waiting = WaitingChallenges(
        ctx, chat, timeout=duels.challenge_timeout, cooldown=duels.cooldown, clock=clock
    )
    fights = Fights(
        storage,
        catalog,
        combat,
        duels.texts,
        replay_of,
        replays,
        auto_equip=auto_equip,
        rng=rng or random.Random(),
    )
    matchmaking = Matchmaking(storage, chat, waiting, fights, replays, duels)
    stats = StatsCommands(storage, chat, duels)

    ctx.subscribe(ServiceStateChanged, waiting.on_service_state)
    ctx.action("duel", matchmaking.duel)
    ctx.action("accept_duel", matchmaking.accept)
    ctx.action("decline_duel", matchmaking.decline)
    ctx.action("duel_stats", stats.duel_stats)
    ctx.action("duel_leaderboard", stats.leaderboard)
    return Duels(ctx, matchmaking, waiting, replays)
