"""The feature's database (``data/cards.sqlite3``): players, their cards and loadouts.

These functions take a ``sqlite3.Connection`` and run on the storage thread, via
``storage.run(...)``; each such call is one transaction. See :mod:`tg_runtime.storage`.

Cards, characters and slot groups are stored by id only. The collections say what
they are, so renaming a card changes it everywhere. Rows that refer to something no longer
in the catalog, or to a card players can't use any more, are kept, but ignored (see
:meth:`~tg_feature_cards.domain.Catalog.player_loadout`).
"""

import logging
import sqlite3
from collections import Counter
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from typing import Literal

from tg_contracts import Viewer
from tg_feature_cards.domain import Card, Catalog, Loadout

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


def upsert_player(db: sqlite3.Connection, viewer: Viewer) -> None:
    """Create the player, or update their names (they can change on Twitch)."""
    db.execute(
        """
        INSERT INTO players (id, login, display_name) VALUES (?, ?, ?)
        ON CONFLICT (id) DO UPDATE SET login = excluded.login, display_name = excluded.display_name
        """,
        (viewer.id, viewer.login, viewer.display_name),
    )


def ensure_player(db: sqlite3.Connection, catalog: Catalog, viewer: Viewer, *, equip: bool) -> bool:
    """Make sure the player exists. New players get ``starter_cards`` once.

    Returns ``True`` when a new player row was created. Starter cards are granted in the
    same transaction; with ``equip`` they are also put into free slots of the active
    character, like cards from a pack.
    """
    exists = db.execute("SELECT 1 FROM players WHERE id = ?", (viewer.id,)).fetchone() is not None
    upsert_player(db, viewer)
    if exists or not catalog.starter_cards:
        return False
    cards = [
        catalog.card_by_id[card_id]
        for card_id, count in catalog.starter_cards.items()
        for _ in range(count)
    ]
    add_cards(db, viewer.id, [card.id for card in cards])
    if equip:
        owned = inventory_of(db, viewer.id)
        character = catalog.active_character(active_character_id(db, viewer.id), owned)
        loadout = catalog.player_loadout(character, loadout_of(db, viewer.id, character.id))
        for slot, card_id in catalog.equip_new(character, loadout, owned, cards):
            append_to_loadout(db, viewer.id, character.id, slot, card_id)
    return True


def inventory_of(db: sqlite3.Connection, player_id: str) -> dict[str, int]:
    """Card id → number of copies owned."""
    rows: list[tuple[str, int]] = db.execute(
        "SELECT card_id, count FROM inventory WHERE player_id = ? ORDER BY card_id", (player_id,)
    ).fetchall()
    return dict(rows)


def add_cards(db: sqlite3.Connection, player_id: str, card_ids: Sequence[str]) -> None:
    db.executemany(
        """
        INSERT INTO inventory (player_id, card_id, count) VALUES (?, ?, 1)
        ON CONFLICT (player_id, card_id) DO UPDATE SET count = count + 1
        """,
        [(player_id, card_id) for card_id in card_ids],
    )


def active_character_id(db: sqlite3.Connection, player_id: str) -> str | None:
    """The chosen character's id; ``None`` if the player never chose (or doesn't exist).

    The choice is kept even when the player no longer owns that character card; use
    :func:`player_view` for the character they actually play."""
    row: tuple[str | None] | None = db.execute(
        "SELECT character FROM players WHERE id = ?", (player_id,)
    ).fetchone()
    return None if row is None else row[0]


def loadout_of(db: sqlite3.Connection, player_id: str, character_id: str) -> Loadout:
    """Slot group id → card ids as stored, in slot order. Not checked against the catalog."""
    rows: list[tuple[str, str]] = db.execute(
        "SELECT slot, card_id FROM loadouts WHERE player_id = ? AND character = ? "
        "ORDER BY slot, position",
        (player_id, character_id),
    ).fetchall()
    loadout: Loadout = {}
    for slot, card_id in rows:
        loadout.setdefault(slot, []).append(card_id)
    return loadout


def append_to_loadout(
    db: sqlite3.Connection, player_id: str, character_id: str, slot: str, card_id: str
) -> None:
    db.execute(
        """
        INSERT INTO loadouts (player_id, character, slot, position, card_id)
        SELECT ?1, ?2, ?3, COALESCE(MAX(position) + 1, 0), ?4 FROM loadouts
        WHERE player_id = ?1 AND character = ?2 AND slot = ?3
        """,
        (player_id, character_id, slot, card_id),
    )


def set_active_character(db: sqlite3.Connection, player_id: str, character_id: str) -> None:
    db.execute("UPDATE players SET character = ? WHERE id = ?", (character_id, player_id))


def replace_loadout(
    db: sqlite3.Connection, player_id: str, character_id: str, loadout: Loadout
) -> None:
    """Store ``loadout`` as the whole loadout of the player's ``character_id``."""
    db.execute(
        "DELETE FROM loadouts WHERE player_id = ? AND character = ?", (player_id, character_id)
    )
    db.executemany(
        "INSERT INTO loadouts (player_id, character, slot, position, card_id)"
        " VALUES (?, ?, ?, ?, ?)",
        [
            (player_id, character_id, slot, position, card_id)
            for slot, card_ids in loadout.items()
            for position, card_id in enumerate(card_ids)
        ],
    )


def receive_cards(
    db: sqlite3.Connection,
    catalog: Catalog,
    viewer: Viewer,
    cards: Sequence[Card],
    *,
    equip: bool,
) -> list[tuple[str, str]]:
    """Give ``viewer`` the ``cards``, and with ``equip`` put them into free slots of their
    active character. Returns the ``(slot group, card id)`` pairs that were equipped."""
    ensure_player(db, catalog, viewer, equip=equip)
    add_cards(db, viewer.id, [card.id for card in cards])
    if not equip:
        return []
    owned = inventory_of(db, viewer.id)
    character = catalog.active_character(active_character_id(db, viewer.id), owned)
    loadout = catalog.player_loadout(character, loadout_of(db, viewer.id, character.id))
    added = catalog.equip_new(character, loadout, owned, cards)
    for slot, card_id in added:
        append_to_loadout(db, viewer.id, character.id, slot, card_id)
    return added


def player_view(
    db: sqlite3.Connection, catalog: Catalog, player_id: str
) -> tuple[dict[str, int], str, Loadout]:
    """What a player has: cards owned, active character id and its (cleaned) loadout.

    The active character is the chosen one while the player may play it (see
    :meth:`~tg_feature_cards.domain.Catalog.active_character`), else the default."""
    owned = inventory_of(db, player_id)
    character = catalog.active_character(active_character_id(db, player_id), owned)
    loadout = catalog.player_loadout(character, loadout_of(db, player_id, character.id))
    return owned, character.id, loadout


# --- Duels ---------------------------------------------------------------------------


def player_by_login(db: sqlite3.Connection, login: str) -> tuple[str, str] | None:
    """``(id, display name)`` of the player with this Twitch login (any case), if known."""
    row: tuple[str, str] | None = db.execute(
        "SELECT id, display_name FROM players WHERE login = ? COLLATE NOCASE", (login,)
    ).fetchone()
    return row


def consume_cards(db: sqlite3.Connection, player_id: str, card_ids: Sequence[str]) -> None:
    """Remove one copy per entry from the inventory, and unequip copies no longer owned.

    Loadouts are checked per character (each may hold every owned copy); the last equipped
    copies are removed first.
    """
    owned = inventory_of(db, player_id)
    for card_id, used in Counter(card_ids).items():
        left = owned.get(card_id, 0) - used
        if left > 0:
            owned[card_id] = left
            db.execute(
                "UPDATE inventory SET count = ? WHERE player_id = ? AND card_id = ?",
                (left, player_id, card_id),
            )
        else:  # the table only holds counts above 0
            owned.pop(card_id, None)
            db.execute(
                "DELETE FROM inventory WHERE player_id = ? AND card_id = ?", (player_id, card_id)
            )
    _unequip_unowned(db, player_id, owned)


def _unequip_unowned(db: sqlite3.Connection, player_id: str, owned: dict[str, int]) -> None:
    """Remove equipped copies beyond ``owned`` from every loadout, the last ones first."""
    characters: list[tuple[str]] = db.execute(
        "SELECT DISTINCT character FROM loadouts WHERE player_id = ?", (player_id,)
    ).fetchall()
    for (character_id,) in characters:
        loadout = loadout_of(db, player_id, character_id)
        equipped = Counter(card_id for ids in loadout.values() for card_id in ids)
        if all(count <= owned.get(card_id, 0) for card_id, count in equipped.items()):
            continue
        for ids in reversed(loadout.values()):
            for index in range(len(ids) - 1, -1, -1):
                card_id = ids[index]
                if equipped[card_id] > owned.get(card_id, 0):
                    del ids[index]
                    equipped[card_id] -= 1
        replace_loadout(db, player_id, character_id, loadout)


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


# --- Boss fights -----------------------------------------------------------------------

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


def boss_setup(db: sqlite3.Connection) -> str | None:
    """Who the next boss fight is set up with, as saved (JSON). ``None``: nobody yet."""
    row: tuple[str] | None = db.execute("SELECT setup FROM boss_setup").fetchone()
    return None if row is None else row[0]


def save_boss_setup(db: sqlite3.Connection, setup: str) -> None:
    db.execute("INSERT OR REPLACE INTO boss_setup (id, setup) VALUES (1, ?)", (setup,))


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


# --- Admin -----------------------------------------------------------------------------


def player_by_id(db: sqlite3.Connection, player_id: str) -> Viewer | None:
    row: tuple[str, str, str] | None = db.execute(
        "SELECT id, login, display_name FROM players WHERE id = ?", (player_id,)
    ).fetchone()
    return None if row is None else Viewer(id=row[0], login=row[1], display_name=row[2])


@dataclass(frozen=True, kw_only=True)
class PlayerSummary:
    player: Viewer
    owned: int
    """Cards, every copy counted."""
    wins: int
    losses: int


def find_players(db: sqlite3.Connection, query: str) -> list[PlayerSummary]:
    """Players whose login or display name contains ``query`` (any case), by name."""
    pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows: list[tuple[str, str, str, int, int, int]] = db.execute(
        """
        WITH owned AS (SELECT player_id, SUM(count) AS cards FROM inventory GROUP BY player_id),
        sides AS (
            SELECT player_a AS id, winner FROM duels UNION ALL SELECT player_b, winner FROM duels
        ),
        results AS (
            SELECT id, COUNT(CASE WHEN winner = id THEN 1 END) AS wins,
                   COUNT(CASE WHEN winner != id THEN 1 END) AS losses
            FROM sides GROUP BY id
        )
        SELECT p.id, p.login, p.display_name,
               COALESCE(o.cards, 0), COALESCE(r.wins, 0), COALESCE(r.losses, 0)
        FROM players p
        LEFT JOIN owned o ON o.player_id = p.id
        LEFT JOIN results r ON r.id = p.id
        WHERE p.login LIKE ?1 ESCAPE '\\' OR p.display_name LIKE ?1 ESCAPE '\\'
        ORDER BY p.display_name COLLATE NOCASE
        """,
        (pattern,),
    ).fetchall()
    return [
        PlayerSummary(
            player=Viewer(id=i, login=login, display_name=name),
            owned=owned,
            wins=wins,
            losses=losses,
        )
        for i, login, name, owned, wins, losses in rows
    ]


def set_card_count(db: sqlite3.Connection, player_id: str, card_id: str, count: int) -> None:
    """Own exactly ``count`` copies of a card (0: none); unequips copies no longer owned."""
    if count > 0:
        db.execute(
            """
            INSERT INTO inventory (player_id, card_id, count) VALUES (?, ?, ?)
            ON CONFLICT (player_id, card_id) DO UPDATE SET count = excluded.count
            """,
            (player_id, card_id, count),
        )
    else:
        db.execute(
            "DELETE FROM inventory WHERE player_id = ? AND card_id = ?", (player_id, card_id)
        )
    _unequip_unowned(db, player_id, inventory_of(db, player_id))


def reset_cards(db: sqlite3.Connection, player_id: str) -> None:
    """Take away every card and loadout, and forget the chosen character. Duels and
    boss fights stay."""
    db.execute("DELETE FROM loadouts WHERE player_id = ?", (player_id,))
    db.execute("DELETE FROM inventory WHERE player_id = ?", (player_id,))
    db.execute("UPDATE players SET character = NULL WHERE id = ?", (player_id,))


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


def owned_totals(db: sqlite3.Connection) -> dict[str, int]:
    """Card id → copies owned by all players together."""
    rows: list[tuple[str, int]] = db.execute(
        "SELECT card_id, SUM(count) FROM inventory GROUP BY card_id"
    ).fetchall()
    return dict(rows)
