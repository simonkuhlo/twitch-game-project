"""Who the next boss fight is set up with, finished boss fights, and who took part."""

import sqlite3
from dataclasses import dataclass
from typing import Literal

from tg_feature_cards.store.cards import consume_cards


def boss_setup(db: sqlite3.Connection) -> str | None:
    """Who the next boss fight is set up with, as saved (JSON). ``None``: nobody yet."""
    row: tuple[str] | None = db.execute("SELECT setup FROM boss_setup").fetchone()
    return None if row is None else row[0]


def save_boss_setup(db: sqlite3.Connection, setup: str) -> None:
    db.execute("INSERT OR REPLACE INTO boss_setup (id, setup) VALUES (1, ?)", (setup,))


type BossFightOutcome = Literal["won", "lost", "time_up", "draw"]
"""For the viewers. ``time_up``: the boss was still alive at the time limit."""


@dataclass(frozen=True, kw_only=True)
class BossFighterRecord:
    player_id: str
    character: str
    joined_at: float
    """Seconds of combat time; 0: there from the start."""
    health: float
    """At the end; 0: they died."""
    burned: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class BossFightRecord:
    fought_at: str
    seed: int
    boss: str
    """Id of its character."""
    outcome: BossFightOutcome
    duration: float
    boss_health: float
    boss_max_health: float
    fighters: tuple[BossFighterRecord, ...]


def record_boss_fight(db: sqlite3.Connection, fight: BossFightRecord) -> None:
    """Store a finished boss fight and use up the consumables that fired, in one transaction."""
    fight_id = db.execute(
        "INSERT INTO boss_fights (fought_at, seed, boss, outcome, duration, boss_health,"
        " boss_max_health) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            fight.fought_at,
            fight.seed,
            fight.boss,
            fight.outcome,
            fight.duration,
            fight.boss_health,
            fight.boss_max_health,
        ),
    ).lastrowid
    db.executemany(
        "INSERT INTO boss_fighters (fight_id, player_id, character, joined_at, health)"
        " VALUES (?, ?, ?, ?, ?)",
        [(fight_id, f.player_id, f.character, f.joined_at, f.health) for f in fight.fighters],
    )
    for fighter in fight.fighters:
        if fighter.burned:
            consume_cards(db, fighter.player_id, fighter.burned)


@dataclass(frozen=True, kw_only=True)
class BossFightEntry:
    """A boss fight from one player's point of view."""

    id: int
    fought_at: str
    boss: str
    outcome: BossFightOutcome
    duration: float
    boss_health: float
    boss_max_health: float
    fighters: int
    """How many took part (without those whose part was deleted)."""
    character: str
    joined_at: float
    health: float


def boss_fights_of(db: sqlite3.Connection, player_id: str, limit: int) -> list[BossFightEntry]:
    """The boss fights the player took part in, the latest first, at most ``limit``."""
    rows: list[
        tuple[int, str, str, BossFightOutcome, float, float, float, int, str, float, float]
    ] = db.execute(
        """
        SELECT b.id, b.fought_at, b.boss, b.outcome, b.duration, b.boss_health,
               b.boss_max_health,
               (SELECT COUNT(*) FROM boss_fighters WHERE fight_id = b.id),
               f.character, f.joined_at, f.health
        FROM boss_fighters f JOIN boss_fights b ON b.id = f.fight_id
        WHERE f.player_id = ? ORDER BY b.fought_at DESC, b.id DESC LIMIT ?
        """,
        (player_id, limit),
    ).fetchall()
    return [
        BossFightEntry(
            id=fight_id,
            fought_at=fought_at,
            boss=boss,
            outcome=outcome,
            duration=duration,
            boss_health=boss_health,
            boss_max_health=boss_max_health,
            fighters=fighters,
            character=character,
            joined_at=joined_at,
            health=health,
        )
        for (
            fight_id,
            fought_at,
            boss,
            outcome,
            duration,
            boss_health,
            boss_max_health,
            fighters,
            character,
            joined_at,
            health,
        ) in rows
    ]


def delete_boss_fights(db: sqlite3.Connection, player_id: str, fight_id: int | None = None) -> int:
    """Forget that the player took part in one boss fight (``fight_id``) or in any; returns in
    how many.

    The others keep theirs; a fight nobody is left in is deleted. Burned cards stay used up.
    """
    if fight_id is None:
        cursor = db.execute("DELETE FROM boss_fighters WHERE player_id = ?", (player_id,))
    else:
        cursor = db.execute(
            "DELETE FROM boss_fighters WHERE player_id = ? AND fight_id = ?", (player_id, fight_id)
        )
    db.execute("DELETE FROM boss_fights WHERE id NOT IN (SELECT fight_id FROM boss_fighters)")
    return cursor.rowcount
