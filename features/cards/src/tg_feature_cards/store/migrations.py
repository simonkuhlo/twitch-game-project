"""The tables, and what is done to a database from before there were collections."""

import logging
import sqlite3
from collections.abc import Sequence
from contextlib import closing

logger = logging.getLogger(__name__)


MIGRATIONS = [
    # 1: players, their cards (a count per card) and a loadout per character.
    """
    CREATE TABLE players (
        id TEXT PRIMARY KEY,
        login TEXT NOT NULL,
        display_name TEXT NOT NULL,
        character TEXT  -- the active character; NULL: the configured default
    );
    CREATE TABLE inventory (
        player_id TEXT NOT NULL REFERENCES players (id),
        card_id TEXT NOT NULL,
        count INTEGER NOT NULL CHECK (count > 0),
        PRIMARY KEY (player_id, card_id)
    );
    CREATE TABLE loadouts (
        player_id TEXT NOT NULL REFERENCES players (id),
        character TEXT NOT NULL,
        slot TEXT NOT NULL,
        position INTEGER NOT NULL,
        card_id TEXT NOT NULL,
        PRIMARY KEY (player_id, character, slot, position)
    );
    """,
    # 2: duel results; wins, losses and draws are counted from them.
    """
    CREATE TABLE duels (
        id INTEGER PRIMARY KEY,
        fought_at TEXT NOT NULL,  -- ISO 8601, UTC
        seed INTEGER NOT NULL,    -- the combat engine's random seed
        player_a TEXT NOT NULL REFERENCES players (id),
        player_b TEXT NOT NULL REFERENCES players (id),
        character_a TEXT NOT NULL,
        character_b TEXT NOT NULL,
        winner TEXT REFERENCES players (id),  -- NULL: a draw
        duration REAL NOT NULL    -- seconds of combat time
    );
    CREATE INDEX duels_by_a ON duels (player_a);
    CREATE INDEX duels_by_b ON duels (player_b);
    """,
    # 3: finished boss fights and who took part.
    """
    CREATE TABLE boss_fights (
        id INTEGER PRIMARY KEY,
        fought_at TEXT NOT NULL,  -- ISO 8601, UTC
        seed INTEGER NOT NULL,    -- the combat engine's random seed
        boss TEXT NOT NULL,       -- its character
        outcome TEXT NOT NULL,    -- won, lost, time_up or draw, for the viewers
        duration REAL NOT NULL,   -- seconds of combat time
        boss_health REAL NOT NULL,  -- at the end
        boss_max_health REAL NOT NULL
    );
    CREATE TABLE boss_fighters (
        fight_id INTEGER NOT NULL REFERENCES boss_fights (id),
        player_id TEXT NOT NULL REFERENCES players (id),
        character TEXT NOT NULL,
        joined_at REAL NOT NULL,  -- seconds of combat time; 0: there from the start
        health REAL NOT NULL,     -- at the end; 0: died
        PRIMARY KEY (fight_id, player_id)
    );
    CREATE INDEX boss_fighters_by_player ON boss_fighters (player_id);
    """,
    # 4: who the next boss fight is set up with.
    """
    CREATE TABLE boss_setup (
        id INTEGER PRIMARY KEY CHECK (id = 1),  -- there is only one
        setup TEXT NOT NULL  -- JSON, see bosses/setup.py
    );
    """,
]


def adopt_ids(db: sqlite3.Connection, card_ids: Sequence[str]) -> None:
    """Once: give cards stored before there were collections the ids they have now.

    A stored ``colt`` becomes ``western/colt`` if that is one of ``card_ids`` (the first one,
    if several collections have a ``colt``). Other old ids stay as they are and are ignored.
    After the first change the database has new ids and is never touched again, so a
    collection added later can't claim old rows. The database is copied to
    ``<name>.before-collections`` first.
    """
    stored: set[str] = {
        row[0]
        for row in db.execute(
            "SELECT card_id FROM inventory UNION SELECT card_id FROM loadouts"
            " UNION SELECT character FROM loadouts UNION SELECT character_a FROM duels"
            " UNION SELECT character_b FROM duels"
            " UNION SELECT character FROM players WHERE character IS NOT NULL"
        )
    }
    if any("/" in card_id for card_id in stored):
        return
    changes: dict[str, str] = {}
    for card_id in card_ids:
        old = card_id.rpartition("/")[2]
        if old in stored:
            changes.setdefault(old, card_id)
    if not changes:
        return
    _, _, file = db.execute("PRAGMA database_list").fetchone()
    if file:  # not for a database in memory
        with closing(sqlite3.connect(f"{file}.before-collections")) as copy:
            db.backup(copy)
    rows = [(new, old) for old, new in changes.items()]
    for column in (
        "inventory SET card_id",
        "loadouts SET card_id",
        "loadouts SET character",
        "players SET character",
        "duels SET character_a",
        "duels SET character_b",
    ):
        name = column.rpartition(" ")[2]
        db.executemany(f"UPDATE {column} = ? WHERE {name} = ?", rows)
    logger.info("Gave %d card ids in the database their collection", len(changes))
