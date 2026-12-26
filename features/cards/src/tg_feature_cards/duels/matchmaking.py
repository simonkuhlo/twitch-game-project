"""Finding an opponent: the actions behind ``!duel``, ``!accept`` and ``!decline``.

Loading cards takes a moment in which others can answer the same challenge. So a challenge is
looked at first and taken only when the fighters are ready: whoever takes it gets the duel, the
others try the next one.
"""

import logging
from functools import partial

from tg_contracts import ActionTriggered, Viewer
from tg_feature_cards import store
from tg_feature_cards.domain.duels import Challenge, Duelist
from tg_feature_cards.duels.chat import target_login
from tg_feature_cards.duels.fight import Fighters, Fights
from tg_feature_cards.duels.queue import ReplayQueue
from tg_feature_cards.duels.settings import DuelSettings
from tg_feature_cards.duels.waiting import WaitingChallenges
from tg_feature_cards.replies import Replies
from tg_runtime import FeatureStorage, log_fields

logger = logging.getLogger(__name__)


class Matchmaking:
    def __init__(
        self,
        storage: FeatureStorage,
        chat: Replies,
        waiting: WaitingChallenges,
        fights: Fights,
        replays: ReplayQueue,
        settings: DuelSettings,
    ) -> None:
        self._storage = storage
        self._chat = chat
        self._waiting = waiting
        self._fights = fights
        self._replays = replays
        self._timeout = settings.challenge_timeout
        self._texts = settings.texts
        self.paused = False
        """Nobody may start to wait."""

    async def duel(self, event: ActionTriggered) -> None:
        """Fight someone who waits already, or wait. A refused redemption is refunded."""
        if not await self._find_duel(event):
            await self._chat.refund(event.redemption_id)

    async def accept(self, event: ActionTriggered) -> None:
        viewer = event.viewer
        while (challenge := self._waiting.acceptable_by(viewer.id)) is not None:
            if self._replays.full:
                await self._chat.say(self._texts.busy.format(viewer=viewer.display_name), event)
                return
            fighters = await self._fights.load_fighters(challenge, viewer)
            for fighter in fighters:
                if not fighter.can_attack:  # the challenge stays open for others
                    await self._chat.say(
                        self._texts.no_weapon.format(
                            viewer=viewer.display_name, player=fighter.name
                        ),
                        event,
                    )
                    return
            if self._waiting.take(challenge):
                await self._fight(challenge, viewer, fighters)
                return
        await self._nothing_to_accept(event)

    async def decline(self, event: ActionTriggered) -> None:
        challenge = self._waiting.decline(event.viewer.id)
        if challenge is None:
            await self._nothing_to_accept(event)
            return
        await self._chat.refund(challenge.redemption_id)
        await self._chat.say(
            self._texts.declined.format(
                challenger=challenge.challenger.name, target=event.viewer.display_name
            ),
            event,
        )

    async def _find_duel(self, event: ActionTriggered) -> bool:
        """``False``: refused."""
        viewer = event.viewer
        me = Duelist(id=viewer.id, name=viewer.display_name)
        login = target_login(event.user_input)
        target: Duelist | None = None
        if login is not None:
            if login == viewer.login:
                await self._chat.say(self._texts.self_challenge.format(viewer=me.name), event)
                return False
            found = await self._storage.run(partial(store.player_by_login, login=login))
            if found is None:
                await self._chat.say(
                    self._texts.unknown_player.format(viewer=me.name, target=login), event
                )
                return False
            target = Duelist(id=found[0], name=found[1])
        if not (await self._fights.load_fighter(viewer)).can_attack:
            await self._chat.say(
                self._texts.no_weapon.format(viewer=me.name, player=me.name), event
            )
            return False

        matched = await self._fight_waiting(event, target)
        if matched is not None:
            return matched
        # Between finding nobody and waiting oneself, nothing may pause to let others run, so two
        # viewers who start waiting at the same time can't miss each other. Awaiting _wait()
        # doesn't pause by itself, and it adds the challenge before it awaits anything.
        return await self._wait(event, me, target)

    async def _fight_waiting(self, event: ActionTriggered, target: Duelist | None) -> bool | None:
        """Fight the best opponent who waits already. ``None``: nobody fits; ``False``: refused."""
        viewer = event.viewer
        unarmed: list[Challenge] = []  # they unequipped their weapons since; keep waiting
        while opponents := [
            challenge
            for challenge in self._waiting.matching(viewer.id, target.id if target else None)
            if challenge not in unarmed
        ]:
            if self._replays.full:
                await self._chat.say(self._texts.busy.format(viewer=viewer.display_name), event)
                return False
            opponent = opponents[0]
            fighters = await self._fights.load_fighters(opponent, viewer)
            if not fighters[0].can_attack:
                unarmed.append(opponent)
            elif self._waiting.take(opponent):
                await self._refund(self._waiting.withdraw(viewer.id))
                await self._fight(opponent, viewer, fighters)
                await self._chat.fulfill(event.redemption_id)
                return True
        return None

    async def _wait(self, event: ActionTriggered, me: Duelist, target: Duelist | None) -> bool:
        """Wait for an opponent, unless a pause or the cooldown refuses it (``False``)."""
        # Await nothing before the challenge is in, see _find_duel().
        if self.paused:  # since this viewer asked for a duel
            await self._chat.say(self._texts.paused.format(viewer=me.name), event)
            return False
        cooldown = self._waiting.cooldown_left(me.id)
        if cooldown > 0:
            await self._chat.say(
                self._texts.cooldown.format(viewer=me.name, seconds=int(cooldown) + 1), event
            )
            return False
        replaced = self._waiting.add(me, target, redemption_id=event.redemption_id)
        await self._refund(replaced)
        if target is None:
            text = self._texts.open_challenge.format(challenger=me.name, timeout=self._timeout)
        else:
            text = self._texts.challenge.format(
                challenger=me.name, target=target.name, timeout=self._timeout
            )
        logger.info(
            "%s challenges %s",
            me.name,
            target.name if target else "anyone",
            extra=log_fields(target=target.id if target else None),
        )
        await self._chat.say(text, event)
        return True

    async def _fight(self, challenge: Challenge, viewer: Viewer, fighters: Fighters) -> None:
        """Fight a challenge that was just taken out, and complete its redemption."""
        try:
            await self._fights.fight(challenge, viewer, fighters)
        except Exception:
            await self._chat.refund(challenge.redemption_id)
            raise
        await self._chat.fulfill(challenge.redemption_id)

    async def _refund(self, challenge: Challenge | None) -> None:
        """Refund a challenge that was taken out without a duel."""
        if challenge is not None:
            await self._chat.refund(challenge.redemption_id)

    async def _nothing_to_accept(self, event: ActionTriggered) -> None:
        await self._chat.say(
            self._texts.nothing_to_accept.format(viewer=event.viewer.display_name), event
        )
