"""Challenges that wait for an opponent, and the refund of those that never get one.

Every way out of waiting (:meth:`~WaitingChallenges.take`, :meth:`~WaitingChallenges.withdraw`,
:meth:`~WaitingChallenges.decline`) also stops the challenge's refund timer. From then on the
caller has to complete its redemption.

The methods that change who waits are deliberately not ``async``: nothing else runs until they
return, so a challenge is never half in or half out.
"""

import asyncio
from collections.abc import Callable

from tg_contracts import ServiceStateChanged
from tg_feature_cards.domain.duels import Challenge, Challenges, Duelist
from tg_feature_cards.replies import Replies
from tg_feature_cards.settings import CardsSettings
from tg_runtime import FeatureContext


class WaitingChallenges:
    def __init__(
        self,
        ctx: FeatureContext[CardsSettings],
        chat: Replies,
        *,
        timeout: int,
        cooldown: int,
        clock: Callable[[], float],
    ) -> None:
        self._ctx = ctx
        self._chat = chat
        self._timeout = timeout
        self._clock = clock
        self._challenges = Challenges(timeout=timeout, cooldown=cooldown)
        self._refunds: dict[str, asyncio.Task[None]] = {}  # redemption → its timer

    def cooldown_left(self, player_id: str) -> float:
        """Seconds until the player may challenge again; 0 if they may now."""
        return self._challenges.cooldown_left(player_id, self._clock())

    def matching(self, player_id: str, target_id: str | None) -> list[Challenge]:
        """The challenges the player could answer now, best first, without taking one."""
        return self._challenges.matching(player_id, target_id, self._clock())

    def acceptable_by(self, player_id: str) -> Challenge | None:
        """The challenge the player would accept now, without taking it."""
        return self._challenges.acceptable_by(player_id, self._clock())

    def add(
        self, challenger: Duelist, target: Duelist | None, *, redemption_id: str | None
    ) -> Challenge | None:
        """Let a challenge wait. Returns the challenger's previous one, which it replaces."""
        replaced = self.withdraw(challenger.id)
        challenge = self._challenges.challenge(
            challenger, target, self._clock(), redemption_id=redemption_id
        )
        if redemption_id is not None:
            self._refunds[redemption_id] = self._ctx.spawn(
                self._refund_unanswered(challenge, redemption_id), name="duel_refund"
            )
        return replaced

    def take(self, challenge: Challenge) -> bool:
        """Take ``challenge`` out. ``False`` if somebody else was faster."""
        taken = self._challenges.remove(challenge)
        if taken:
            self._stop_refund(challenge)
        return taken

    def withdraw(self, player_id: str) -> Challenge | None:
        """Take out the challenge the player made and return it."""
        return self._taken(self._challenges.withdraw(player_id, self._clock()))

    def decline(self, player_id: str) -> Challenge | None:
        """Take out the oldest challenge addressed to the player and return it."""
        return self._taken(self._challenges.decline(player_id, self._clock()))

    async def cancel_all(self) -> None:
        """Take out every challenge, then refund those that were paid for."""
        cancelled = [c for c in self._challenges.pending(self._clock()) if self.take(c)]
        await asyncio.gather(*(self._chat.refund(c.redemption_id) for c in cancelled))

    async def on_service_state(self, event: ServiceStateChanged) -> None:
        """Refund everyone who waits when the system stops."""
        # The gateway stops before the game does, and only once this returns. Afterwards nobody
        # could refund the waiting redemptions any more.
        if event.service == "twitch" and event.state == "stopping":
            for challenge in self._challenges.pending(self._clock()):
                if challenge.redemption_id is not None and self.take(challenge):
                    await self._chat.refund(challenge.redemption_id)

    async def _refund_unanswered(self, challenge: Challenge, redemption_id: str) -> None:
        await asyncio.sleep(self._timeout)
        del self._refunds[redemption_id]
        self._challenges.remove(challenge)  # timers aren't exact: it may have a moment left
        await self._chat.refund(redemption_id)

    def _taken(self, challenge: Challenge | None) -> Challenge | None:
        if challenge is not None:
            self._stop_refund(challenge)
        return challenge

    def _stop_refund(self, challenge: Challenge) -> None:
        if challenge.redemption_id is not None:
            timer = self._refunds.pop(challenge.redemption_id, None)
            if timer is not None:
                timer.cancel()
