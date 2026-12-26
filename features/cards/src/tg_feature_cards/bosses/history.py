"""The boss fights a player took part in, as the admin area shows them."""

import sqlite3

from pydantic import BaseModel

from tg_feature_cards import store
from tg_feature_cards.settings import CardsGame


class BossFightInfo(BaseModel):
    """A boss fight from one player's point of view."""

    id: int
    fought_at: str
    """ISO 8601, UTC."""
    boss: str
    """Name of its character."""
    outcome: store.BossFightOutcome
    duration: float
    """Seconds of combat time."""
    boss_health: float
    """At the end."""
    boss_max_health: float
    fighters: int
    """How many took part."""
    character: str
    """Name of the player's character."""
    joined_at: float
    """Seconds of combat time; 0: there from the start."""
    health: float
    """The player's at the end; 0: they died."""


def boss_fight_infos(
    db: sqlite3.Connection, settings: CardsGame, player_id: str, limit: int
) -> list[BossFightInfo]:
    """The player's latest boss fights, with character names (ids of characters no longer
    there)."""

    def name(character_id: str) -> str:
        character = settings.character_by_id.get(character_id)
        return character.name if character else character_id

    return [
        BossFightInfo(
            id=f.id,
            fought_at=f.fought_at,
            boss=name(f.boss),
            outcome=f.outcome,
            duration=f.duration,
            boss_health=f.boss_health,
            boss_max_health=f.boss_max_health,
            fighters=f.fighters,
            character=name(f.character),
            joined_at=f.joined_at,
            health=f.health,
        )
        for f in store.boss_fights_of(db, player_id, limit)
    ]
