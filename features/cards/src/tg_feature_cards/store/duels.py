"""Duel results; wins, losses and draws are counted from them."""

import sqlite3
from dataclasses import dataclass
from typing import Literal

from tg_feature_cards.store.cards import consume_cards


@dataclass(frozen=True, kw_only=True)
class DuelRecord:
    fought_at: str
    seed: int
    player_a: str
    player_b: str
    character_a: str
    character_b: str
    winner: str | None
    duration: float
    burned_a: tuple[str, ...] = ()
    burned_b: tuple[str, ...] = ()


def record_duel(db: sqlite3.Connection, duel: DuelRecord) -> None:
    """Store a duel's result and use up the consumables that fired, in one transaction."""
    db.execute(
        "INSERT INTO duels (fought_at, seed, player_a, player_b, character_a, character_b,"
        " winner, duration) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            duel.fought_at,
            duel.seed,
            duel.player_a,
            duel.player_b,
            duel.character_a,
            duel.character_b,
            duel.winner,
            duel.duration,
        ),
    )
    consume_cards(db, duel.player_a, duel.burned_a)
    consume_cards(db, duel.player_b, duel.burned_b)


@dataclass(frozen=True, kw_only=True)
class DuelStats:
    name: str
    wins: int = 0
    losses: int = 0
    draws: int = 0


_STATS = """
    SELECT p.display_name,
           COUNT(CASE WHEN d.winner = p.id THEN 1 END),
           COUNT(CASE WHEN d.winner IS NOT NULL AND d.winner != p.id THEN 1 END),
           COUNT(CASE WHEN d.id IS NOT NULL AND d.winner IS NULL THEN 1 END)
    FROM players p
    LEFT JOIN duels d ON p.id IN (d.player_a, d.player_b)
"""


def duel_stats(db: sqlite3.Connection, player_id: str) -> DuelStats | None:
    """Wins, losses and draws of a player; ``None`` if there is no such player."""
    row: tuple[str, int, int, int] | None = db.execute(
        _STATS + " WHERE p.id = ? GROUP BY p.id", (player_id,)
    ).fetchone()
    if row is None:
        return None
    name, wins, losses, draws = row
    return DuelStats(name=name, wins=wins, losses=losses, draws=draws)


def leaderboard(db: sqlite3.Connection, size: int) -> list[DuelStats]:
    """The players with the most wins (then fewest losses), at most ``size``, who dueled."""
    rows: list[tuple[str, int, int, int]] = db.execute(
        _STATS + " WHERE d.id IS NOT NULL GROUP BY p.id"
        " ORDER BY 2 DESC, 3 ASC, p.display_name COLLATE NOCASE LIMIT ?",
        (size,),
    ).fetchall()
    return [DuelStats(name=n, wins=w, losses=lo, draws=dr) for n, w, lo, dr in rows]


@dataclass(frozen=True, kw_only=True)
class DuelEntry:
    """A duel from one player's point of view."""

    id: int
    fought_at: str
    character: str
    opponent_id: str
    opponent: str
    """The opponent's display name."""
    opponent_character: str
    result: Literal["win", "loss", "draw"]
    duration: float


def duels_of(db: sqlite3.Connection, player_id: str, limit: int) -> list[DuelEntry]:
    """The player's duels, the latest first, at most ``limit``."""
    rows: list[tuple[int, str, str, str, str, str, str, str | None, float]] = db.execute(
        """
        SELECT d.id, d.fought_at, d.player_a, d.player_b, d.character_a, d.character_b,
               o.display_name, d.winner, d.duration
        FROM duels d
        JOIN players o ON o.id = CASE WHEN d.player_a = ?1 THEN d.player_b ELSE d.player_a END
        WHERE ?1 IN (d.player_a, d.player_b)
        ORDER BY d.fought_at DESC, d.id DESC LIMIT ?2
        """,
        (player_id, limit),
    ).fetchall()
    entries: list[DuelEntry] = []
    for duel_id, fought_at, a, b, char_a, char_b, opponent, winner, duration in rows:
        mine = a == player_id
        entries.append(
            DuelEntry(
                id=duel_id,
                fought_at=fought_at,
                character=char_a if mine else char_b,
                opponent_id=b if mine else a,
                opponent=opponent,
                opponent_character=char_b if mine else char_a,
                result="draw" if winner is None else "win" if winner == player_id else "loss",
                duration=duration,
            )
        )
    return entries


def delete_duels(db: sqlite3.Connection, player_id: str, duel_id: int | None = None) -> int:
    """Delete one of the player's duels (``duel_id``) or all of them; returns how many.

    This changes the opponents' stats too. Cards burned in those duels stay used up.
    """
    if duel_id is None:
        cursor = db.execute("DELETE FROM duels WHERE ?1 IN (player_a, player_b)", (player_id,))
    else:
        cursor = db.execute(
            "DELETE FROM duels WHERE id = ?1 AND ?2 IN (player_a, player_b)", (duel_id, player_id)
        )
    return cursor.rowcount
