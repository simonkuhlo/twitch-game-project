"""The stored results in chat: the actions behind ``!duelstats`` and ``!leaderboard``."""

from functools import partial

from tg_contracts import ActionTriggered
from tg_feature_cards import store
from tg_feature_cards.duels.chat import target_login
from tg_feature_cards.duels.settings import DuelSettings
from tg_feature_cards.replies import Replies
from tg_runtime import FeatureStorage


class StatsCommands:
    def __init__(self, storage: FeatureStorage, chat: Replies, settings: DuelSettings) -> None:
        self._storage = storage
        self._chat = chat
        self._leaderboard_size = settings.leaderboard_size
        self._texts = settings.texts

    async def duel_stats(self, event: ActionTriggered) -> None:
        """The viewer's own results, or those of the player they name."""
        viewer = event.viewer
        login = target_login(event.user_input)
        player_id = viewer.id
        if login is not None and login != viewer.login:
            found = await self._storage.run(partial(store.player_by_login, login=login))
            if found is None:
                await self._chat.say(
                    self._texts.unknown_player.format(viewer=viewer.display_name, target=login),
                    event,
                )
                return
            player_id = found[0]
        stats = await self._storage.run(partial(store.duel_stats, player_id=player_id))
        stats = stats or store.DuelStats(name=viewer.display_name)
        await self._chat.say(
            self._texts.stats.format(
                player=stats.name, wins=stats.wins, losses=stats.losses, draws=stats.draws
            ),
            event,
        )

    async def leaderboard(self, event: ActionTriggered) -> None:
        board = await self._storage.run(partial(store.leaderboard, size=self._leaderboard_size))
        if not board:
            await self._chat.say(self._texts.leaderboard_empty.format(), event)
            return
        entries = ", ".join(
            self._texts.leaderboard_entry.format(
                rank=rank, player=s.name, wins=s.wins, losses=s.losses, draws=s.draws
            )
            for rank, s in enumerate(board, start=1)
        )
        await self._chat.say(self._texts.leaderboard.format(entries=entries), event)
