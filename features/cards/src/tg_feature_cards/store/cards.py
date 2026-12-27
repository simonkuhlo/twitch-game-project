"""The cards players own (a count per card) and the loadouts they made of them."""

import sqlite3
from collections import Counter
from collections.abc import Sequence

from tg_feature_cards.domain import Loadout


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


def owned_totals(db: sqlite3.Connection) -> dict[str, int]:
    """Card id → copies owned by all players together."""
    rows: list[tuple[str, int]] = db.execute(
        "SELECT card_id, SUM(count) FROM inventory GROUP BY card_id"
    ).fetchall()
    return dict(rows)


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
