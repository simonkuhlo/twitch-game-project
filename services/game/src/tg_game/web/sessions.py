"""Logged-in viewers and the streamer's operator sessions (:mod:`tg_game.web.operator`), kept in
``<data_dir>/web.sqlite3`` so logins survive restarts.

The same database remembers the broadcaster, so admins are known even while Twitch is off.

The browser holds a random token in a cookie; only its SHA-256 hash is stored, so the
database alone can't be used to log in.
"""

import secrets
import sqlite3
import time
from pathlib import Path

from tg_contracts import Viewer
from tg_game.web.operator import token_hash
from tg_runtime import FeatureStorage

MIGRATIONS = [
    """
    CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY,
        viewer_id TEXT NOT NULL,
        login TEXT NOT NULL,
        display_name TEXT NOT NULL,
        expires_at REAL NOT NULL
    );
    """,
    """
    CREATE TABLE broadcaster (
        one INTEGER PRIMARY KEY CHECK (one = 1),  -- at most one row
        viewer_id TEXT NOT NULL,
        login TEXT NOT NULL,
        display_name TEXT NOT NULL
    );
    """,
    # Not in the table of the viewers, so an operator can't be mistaken for one.
    """
    CREATE TABLE operator_sessions (
        token_hash TEXT PRIMARY KEY,
        expires_at REAL NOT NULL
    );
    """,
]


class SessionStore:
    def __init__(self, path: Path, *, days: int) -> None:
        self._storage = FeatureStorage(path, MIGRATIONS)
        self._seconds = days * 86400

    async def create(self, viewer: Viewer) -> str:
        """Log ``viewer`` in; returns the token for the cookie."""
        token = secrets.token_urlsafe(32)
        expires = time.time() + self._seconds

        def insert(db: sqlite3.Connection) -> None:
            db.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))
            db.execute(
                "INSERT INTO sessions VALUES (?, ?, ?, ?, ?)",
                (token_hash(token), viewer.id, viewer.login, viewer.display_name, expires),
            )

        await self._storage.run(insert)
        return token

    async def viewer(self, token: str) -> Viewer | None:
        def find(db: sqlite3.Connection) -> Viewer | None:
            row = db.execute(
                "SELECT viewer_id, login, display_name FROM sessions"
                " WHERE token_hash = ? AND expires_at >= ?",
                (token_hash(token), time.time()),
            ).fetchone()
            if row is None:
                return None
            return Viewer(id=row[0], login=row[1], display_name=row[2])

        return await self._storage.run(find)

    async def delete(self, token: str) -> None:
        await self._storage.run(
            lambda db: db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))
        )

    async def create_operator(self, *, seconds: float) -> str:
        """Start an operator session; returns the token for the cookie."""
        token = secrets.token_urlsafe(32)

        def insert(db: sqlite3.Connection) -> None:
            now = time.time()
            db.execute("DELETE FROM operator_sessions WHERE expires_at < ?", (now,))
            db.execute(
                "INSERT INTO operator_sessions VALUES (?, ?)", (token_hash(token), now + seconds)
            )

        await self._storage.run(insert)
        return token

    async def is_operator(self, token: str) -> bool:
        def find(db: sqlite3.Connection) -> bool:
            row = db.execute(
                "SELECT 1 FROM operator_sessions WHERE token_hash = ? AND expires_at >= ?",
                (token_hash(token), time.time()),
            ).fetchone()
            return row is not None

        return await self._storage.run(find)

    async def delete_operator(self, token: str) -> None:
        await self._storage.run(
            lambda db: db.execute(
                "DELETE FROM operator_sessions WHERE token_hash = ?", (token_hash(token),)
            )
        )

    async def broadcaster(self) -> Viewer | None:
        def find(db: sqlite3.Connection) -> Viewer | None:
            row = db.execute("SELECT viewer_id, login, display_name FROM broadcaster").fetchone()
            return None if row is None else Viewer(id=row[0], login=row[1], display_name=row[2])

        return await self._storage.run(find)

    async def set_broadcaster(self, viewer: Viewer) -> None:
        await self._storage.run(
            lambda db: db.execute(
                "INSERT OR REPLACE INTO broadcaster VALUES (1, ?, ?, ?)",
                (viewer.id, viewer.login, viewer.display_name),
            )
        )

    async def close(self) -> None:
        await self._storage.close()
