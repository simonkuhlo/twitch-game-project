"""The feature's database (``data/cards.sqlite3``): players, their cards and loadouts.

These functions take a ``sqlite3.Connection`` and run on the storage thread, via
``storage.run(...)``; each such call is one transaction. See :mod:`tg_runtime.storage`.

Cards, characters and slot groups are stored by id only. The catalog in config says what
they are, so renaming a card changes it everywhere. Rows that refer to something no longer
in the catalog are kept, but ignored (see :func:`~tg_feature_cards.domain.clean_loadout`).
"""

import sqlite3
from collections.abc import Sequence

from tg_contracts import Viewer
from tg_feature_cards.domain import Card, Catalog, Loadout, auto_equip, clean_loadout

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
]


def upsert_player(db: sqlite3.Connection, viewer: Viewer) -> None:
    """Create the player, or update their names (they can change on Twitch)."""
    db.execute(
        """
        INSERT INTO players (id, login, display_name) VALUES (?, ?, ?)
        ON CONFLICT (id) DO UPDATE SET login = excluded.login, display_name = excluded.display_name
        """,
        (viewer.id, viewer.login, viewer.display_name),
    )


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
    """The chosen character's id; ``None`` if the player never chose (or doesn't exist)."""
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
    upsert_player(db, viewer)
    add_cards(db, viewer.id, [card.id for card in cards])
    if not equip:
        return []
    character = catalog.character(active_character_id(db, viewer.id))
    stored = loadout_of(db, viewer.id, character.id)
    loadout = clean_loadout(character, stored, catalog.card_by_id)
    owned = inventory_of(db, viewer.id)
    added = auto_equip(character, loadout, owned, cards, catalog.card_by_id)
    for slot, card_id in added:
        append_to_loadout(db, viewer.id, character.id, slot, card_id)
    return added


def player_view(
    db: sqlite3.Connection, catalog: Catalog, player_id: str
) -> tuple[dict[str, int], str, Loadout]:
    """What a player has: cards owned, active character id and its (cleaned) loadout."""
    character = catalog.character(active_character_id(db, player_id))
    loadout = clean_loadout(character, loadout_of(db, player_id, character.id), catalog.card_by_id)
    return inventory_of(db, player_id), character.id, loadout
