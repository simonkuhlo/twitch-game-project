"""The fight of a duel: load both fighters, simulate, store the result and queue its replay."""

import logging
import random
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from functools import partial
from typing import Protocol

from pydantic import JsonValue

from tg_contracts import Viewer
from tg_feature_cards import store
from tg_feature_cards.domain import Catalog, Loadout
from tg_feature_cards.domain.combat import Combatant, CombatResult, CombatRules, combatant, simulate
from tg_feature_cards.domain.duels import Challenge
from tg_feature_cards.duels.queue import Replay, ReplayQueue
from tg_feature_cards.duels.settings import DuelTexts
from tg_runtime import FeatureStorage, log_fields

logger = logging.getLogger(__name__)

type Fighters = tuple[Combatant, Combatant]
"""The challenger and who answers the challenge."""

type PlayerView = tuple[dict[str, int], str, Loadout]
"""What :func:`store.player_view` returns."""


class ReplayCue(Protocol):
    """Makes a fight's ``duel`` cue: its data and duration in milliseconds."""

    def __call__(
        self, result: CombatResult, fighters: Sequence[Combatant]
    ) -> tuple[dict[str, JsonValue], int]: ...


class Fights:
    def __init__(
        self,
        storage: FeatureStorage,
        catalog: Catalog,
        combat: CombatRules,
        texts: DuelTexts,
        cue_of: ReplayCue,
        replays: ReplayQueue,
        *,
        auto_equip: bool,
        rng: random.Random,
    ) -> None:
        self._storage = storage
        self._catalog = catalog
        self._combat = combat
        self._texts = texts
        self._cue_of = cue_of
        self._replays = replays
        self._auto_equip = auto_equip
        self._rng = rng

    async def load_fighter(self, viewer: Viewer) -> Combatant:
        """The viewer as they would fight now. New players get their starter cards."""

        def view(db: sqlite3.Connection) -> PlayerView:
            store.ensure_player(db, self._catalog, viewer, equip=self._auto_equip)
            return store.player_view(db, self._catalog, viewer.id)

        return self._fighter(await self._storage.run(view), viewer.id, viewer.display_name)

    async def load_fighters(self, challenge: Challenge, viewer: Viewer) -> Fighters:
        """The challenger and ``viewer``, who answers, as they would fight now."""
        challenger = challenge.challenger

        def both_views(db: sqlite3.Connection) -> tuple[PlayerView, PlayerView]:
            store.ensure_player(db, self._catalog, viewer, equip=self._auto_equip)
            a = store.player_view(db, self._catalog, challenger.id)
            b = store.player_view(db, self._catalog, viewer.id)
            return a, b

        a_view, b_view = await self._storage.run(both_views)
        return (
            self._fighter(a_view, challenger.id, challenger.name),
            self._fighter(b_view, viewer.id, viewer.display_name),
        )

    async def fight(self, challenge: Challenge, viewer: Viewer, fighters: Fighters) -> None:
        a, b = fighters
        seed = self._rng.randrange(2**31)
        result = simulate([[a], [b]], self._combat, random.Random(seed))
        ids = (challenge.challenger.id, viewer.id)
        await self._storage.run(
            partial(
                store.record_duel,
                duel=store.DuelRecord(
                    fought_at=datetime.now(UTC).isoformat(timespec="seconds"),
                    seed=seed,
                    player_a=ids[0],
                    player_b=ids[1],
                    character_a=a.character.id,
                    character_b=b.character.id,
                    winner=None if result.winner is None else ids[result.winner],
                    duration=result.duration,
                    burned_a=result.burned[a.id],
                    burned_b=result.burned[b.id],
                ),
            )
        )
        logger.info(
            "Duel %s vs %s: %s",
            a.name,
            b.name,
            "draw" if result.winner is None else f"{fighters[result.winner].name} wins",
            extra=log_fields(seed=seed, duration=result.duration),
        )
        cue, duration_ms = self._cue_of(result, fighters)
        self._replays.add(
            Replay(
                cue=cue,
                duration_ms=duration_ms,
                starting=self._texts.starting.format(a=a.name, b=b.name),
                result=self._result_text(result, fighters),
            )
        )

    def _fighter(self, view: PlayerView, viewer_id: str, name: str) -> Combatant:
        _, character_id, loadout = view
        return combatant(
            name,
            self._catalog.character(character_id),
            loadout,
            self._catalog.card_by_id,
            id=viewer_id,
        )

    def _result_text(self, result: CombatResult, fighters: Fighters) -> str:
        texts = self._texts
        burned = ""
        for fighter in fighters:
            if used := result.burned[fighter.id]:
                names = ", ".join(self._catalog.card_by_id[card_id].name for card_id in used)
                burned += texts.burned.format(player=fighter.name, cards=names)
        if result.winner is None:
            return texts.draw.format(a=fighters[0].name, b=fighters[1].name, burned=burned)
        winner, loser = fighters[result.winner], fighters[1 - result.winner]
        return texts.won.format(winner=winner.name, loser=loser.name, burned=burned)
