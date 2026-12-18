"""Inventories in the looter's own database (``data/looter.sqlite3``).

These functions take a ``sqlite3.Connection`` and run on the storage thread, via
``storage.run(...)``. See :mod:`tg_runtime.storage`.
"""

import sqlite3

from tg_contracts import Viewer

MIGRATIONS = [
    # 1: viewers and what they own. Items are stored by id, with a count per viewer.
    """
    CREATE TABLE viewers (
        id TEXT PRIMARY KEY,
        login TEXT NOT NULL,
        display_name TEXT NOT NULL
    );
    CREATE TABLE inventory (
        viewer_id TEXT NOT NULL REFERENCES viewers (id),
        item_id TEXT NOT NULL,
        count INTEGER NOT NULL CHECK (count > 0),
        PRIMARY KEY (viewer_id, item_id)
    );
    """,
]


def add_item(db: sqlite3.Connection, viewer: Viewer, item_id: str) -> None:
    db.execute(
        """
        INSERT INTO viewers (id, login, display_name) VALUES (?, ?, ?)
        ON CONFLICT (id) DO UPDATE SET login = excluded.login, display_name = excluded.display_name
        """,
        (viewer.id, viewer.login, viewer.display_name),
    )
    db.execute(
        """
        INSERT INTO inventory (viewer_id, item_id, count) VALUES (?, ?, 1)
        ON CONFLICT (viewer_id, item_id) DO UPDATE SET count = count + 1
        """,
        (viewer.id, item_id),
    )


def items_of(db: sqlite3.Connection, viewer_id: str) -> dict[str, int]:
    """Item id → count for one viewer."""
    rows = db.execute(
        "SELECT item_id, count FROM inventory WHERE viewer_id = ? ORDER BY item_id", (viewer_id,)
    ).fetchall()
    return {item_id: count for item_id, count in rows}
