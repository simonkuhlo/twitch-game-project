"""Per-feature persistent storage: one SQLite database file per feature.

Each feature gets its own file (``<data_dir>/<feature key>.sqlite3``), so features can't
see or break each other's tables, and removing a feature means deleting one file.

SQLite's Python driver (``sqlite3``) is synchronous. To keep the event loop free, every
database call runs on a **dedicated worker thread** that owns the connection; features hand
it a plain function and ``await`` the result::

    def add_item(db: sqlite3.Connection) -> None:
        db.execute("INSERT INTO items VALUES (?, ?)", (viewer_id, item))

    await storage.run(add_item)

Each ``run()`` is one transaction: committed if the function returns, rolled back if it
raises. Because there is only one worker thread, calls never overlap.

The schema is created and evolved by **migrations**: a list of SQL scripts. The database
remembers how many have been applied (SQLite's ``PRAGMA user_version``), and on opening it
applies the rest in order. Never edit a migration once released; append a new one.
"""

import asyncio
import logging
import sqlite3
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

logger = logging.getLogger(__name__)


class FeatureStorage:
    def __init__(
        self,
        path: Path,
        migrations: Sequence[str] = (),
        *,
        prepare: Callable[[sqlite3.Connection], None] | None = None,
    ) -> None:
        """``prepare`` runs in its own transaction each time the database is opened, after the
        migrations: for changes to the data that plain SQL scripts can't express."""
        self.path = path
        self._prepare = prepare
        self._migrations = tuple(migrations)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"db:{path.stem}")
        self._connection: sqlite3.Connection | None = None

    async def run[T](self, work: Callable[[sqlite3.Connection], T]) -> T:
        """Run ``work(connection)`` on the database thread, inside a transaction."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._transaction, work)

    async def close(self) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._executor, self._close)
        self._executor.shutdown(wait=True)

    # --- Everything below runs on the database thread ---------------------------

    def _transaction[T](self, work: Callable[[sqlite3.Connection], T]) -> T:
        connection = self._connection or self._open()
        with connection:  # commit on success, roll back on an exception
            return work(connection)

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        connection.execute("PRAGMA foreign_keys = ON")
        self._migrate(connection)
        if self._prepare is not None:
            try:
                with connection:
                    self._prepare(connection)
            except BaseException:
                connection.close()
                raise
        self._connection = connection
        return connection

    def _migrate(self, connection: sqlite3.Connection) -> None:
        (applied,) = connection.execute("PRAGMA user_version").fetchone()
        if applied > len(self._migrations):
            raise RuntimeError(
                f"{self.path} was written by a newer version ({applied} migrations, "
                f"this version knows {len(self._migrations)})"
            )
        for number, script in enumerate(self._migrations[applied:], start=applied + 1):
            # Script and version bump in one transaction: a failing migration leaves no trace.
            try:
                connection.executescript(
                    f"BEGIN; {script.strip().rstrip(';')}; PRAGMA user_version = {number}; COMMIT;"
                )
            except sqlite3.Error:
                if connection.in_transaction:
                    connection.rollback()
                connection.close()
                raise
            logger.info("Applied migration %d to %s", number, self.path)

    def _close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None
