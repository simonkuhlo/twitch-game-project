"""A player's fought duels, as the player page and the admin panel show them."""

import sqlite3
from typing import Literal

from pydantic import BaseModel

from tg_feature_cards import store
from tg_feature_cards.settings import CardsGame


class DuelInfo(BaseModel):
    """A duel from one player's point of view."""

    id: int
    fought_at: str
    """ISO 8601, UTC."""
    character: str
    """Name of the player's character."""
    opponent: str
    opponent_character: str
    result: Literal["win", "loss", "draw"]
    duration: float
    """Seconds of combat time."""


class DuelStatsInfo(BaseModel):
    wins: int = 0
    losses: int = 0
    draws: int = 0


def duel_stats_info(db: sqlite3.Connection, player_id: str) -> DuelStatsInfo:
    stats = store.duel_stats(db, player_id)
    if stats is None:
        return DuelStatsInfo()
    return DuelStatsInfo(wins=stats.wins, losses=stats.losses, draws=stats.draws)


def duel_infos(
    db: sqlite3.Connection, settings: CardsGame, player_id: str, limit: int
) -> list[DuelInfo]:
    """The player's latest duels, with character names (ids of characters no longer there)."""

    def name(character_id: str) -> str:
        character = settings.character_by_id.get(character_id)
        return character.name if character else character_id

    return [
        DuelInfo(
            id=d.id,
            fought_at=d.fought_at,
            character=name(d.character),
            opponent=d.opponent,
            opponent_character=name(d.opponent_character),
            result=d.result,
            duration=d.duration,
        )
        for d in (store.duels_of(db, player_id, limit) if limit > 0 else [])
    ]
