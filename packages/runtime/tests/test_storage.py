import sqlite3
import threading
from pathlib import Path

import pytest

from tg_runtime import FeatureStorage

V1 = "CREATE TABLE items (viewer TEXT, item TEXT)"
V2 = "ALTER TABLE items ADD COLUMN count INTEGER NOT NULL DEFAULT 1;"


def rows(db: sqlite3.Connection) -> list[tuple[object, ...]]:
    return db.execute("SELECT * FROM items ORDER BY viewer").fetchall()


async def test_applies_migrations_and_persists(tmp_path: Path):
    path = tmp_path / "data" / "demo.sqlite3"
    storage = FeatureStorage(path, [V1])
    await storage.run(lambda db: db.execute("INSERT INTO items VALUES ('alice', 'sword')"))
    await storage.close()

    reopened = FeatureStorage(path, [V1, V2])  # a later version adds a migration
    assert await reopened.run(rows) == [("alice", "sword", 1)]
    assert await reopened.run(lambda db: db.execute("PRAGMA user_version").fetchone()) == (2,)
    await reopened.close()


async def test_run_is_a_transaction(tmp_path: Path):
    storage = FeatureStorage(tmp_path / "demo.sqlite3", [V1])

    def insert_then_fail(db: sqlite3.Connection) -> None:
        db.execute("INSERT INTO items VALUES ('alice', 'sword')")
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        await storage.run(insert_then_fail)
    assert await storage.run(rows) == []
    await storage.close()


async def test_failed_migration_leaves_no_trace(tmp_path: Path):
    path = tmp_path / "demo.sqlite3"
    broken = FeatureStorage(path, [V1, "CREATE TABLE extra (x); SELECT nope FROM nowhere"])
    with pytest.raises(sqlite3.OperationalError):
        await broken.run(rows)
    await broken.close()

    storage = FeatureStorage(path, [V1])
    tables = await storage.run(
        lambda db: db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    )
    assert tables == [("items",)]
    await storage.close()


async def test_refuses_database_from_newer_version(tmp_path: Path):
    path = tmp_path / "demo.sqlite3"
    newer = FeatureStorage(path, [V1, V2])
    await newer.run(rows)
    await newer.close()

    older = FeatureStorage(path, [V1])
    with pytest.raises(RuntimeError, match="newer version"):
        await older.run(rows)
    await older.close()


async def test_work_runs_off_the_event_loop_thread(tmp_path: Path):
    storage = FeatureStorage(tmp_path / "demo.sqlite3")
    worker = await storage.run(lambda _: threading.current_thread())
    assert worker is not threading.current_thread()
    await storage.close()
