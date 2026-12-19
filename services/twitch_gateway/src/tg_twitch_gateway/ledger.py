"""The gateway's memory: which redemptions it handled and which rewards belong to which action.

Twitch may deliver a notification twice, EventSub doesn't replay what happened while we
were disconnected, and the process can stop at any point. To still handle every redemption
exactly once, the gateway writes down each step in a small SQLite database
(``data/twitch.sqlite3`` by default) before acting on it:

    (not in the ledger)  never seen: handle it (or apply ``pending_redemptions``)
    triggered            ``ActionTriggered`` was published; the outcome isn't known yet
    owed                 the outcome is known, but Twitch hasn't confirmed it yet
    done                 Twitch has the outcome
    ignored              found waiting in the queue, left alone (``pending_redemptions``)

:meth:`Ledger.claim` is the one gate: it inserts the redemption only if it isn't there, in
one SQL statement, so of two concurrent attempts exactly one wins.
"""

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, cast

from tg_runtime import FeatureStorage

type RedemptionState = Literal["triggered", "owed", "done", "ignored"]
type Outcome = Literal["fulfilled", "canceled"]

MIGRATIONS = [
    """
    CREATE TABLE rewards (
        reward_id TEXT PRIMARY KEY,
        action    TEXT NOT NULL
    );
    CREATE TABLE redemptions (
        redemption_id TEXT PRIMARY KEY,
        reward_id     TEXT NOT NULL,
        state         TEXT NOT NULL,
        outcome       TEXT,
        updated_at    TEXT NOT NULL
    );
    CREATE INDEX redemptions_by_state ON redemptions (state);
    """,
    # 2: the trigger's args (JSON), passed on in ActionTriggered
    "ALTER TABLE rewards ADD COLUMN args TEXT NOT NULL DEFAULT '{}';",
]


@dataclass(frozen=True)
class RewardTarget:
    """What a redemption of a reward triggers: an action, with its trigger's args."""

    action: str
    args: dict[str, str] = field(default_factory=dict[str, str])


@dataclass(frozen=True)
class LedgerEntry:
    redemption_id: str
    reward_id: str
    state: RedemptionState
    outcome: Outcome | None


class Ledger:
    def __init__(self, path: Path) -> None:
        # The same SQLite-on-a-worker-thread storage features get (tg_runtime.storage).
        self._storage = FeatureStorage(path, MIGRATIONS)

    async def close(self) -> None:
        await self._storage.close()

    # --- Rewards -----------------------------------------------------------------

    async def remember_reward(self, reward_id: str, target: RewardTarget) -> None:
        def work(db: sqlite3.Connection) -> None:
            db.execute(
                "INSERT INTO rewards (reward_id, action, args) VALUES (?, ?, ?) "
                "ON CONFLICT (reward_id) DO UPDATE SET action = excluded.action, "
                "args = excluded.args",
                (reward_id, target.action, json.dumps(target.args, sort_keys=True)),
            )

        await self._storage.run(work)

    async def reward_targets(self) -> dict[str, RewardTarget]:
        """Reward id → what it triggers, for every reward this app ever created."""

        def work(db: sqlite3.Connection) -> dict[str, RewardTarget]:
            rows: list[tuple[str, str, str]] = db.execute(
                "SELECT reward_id, action, args FROM rewards"
            ).fetchall()
            return {
                reward_id: RewardTarget(action, _args(args)) for reward_id, action, args in rows
            }

        return await self._storage.run(work)

    # --- Redemptions -------------------------------------------------------------

    async def claim(
        self, redemption_id: str, reward_id: str, state: RedemptionState = "triggered"
    ) -> bool:
        """Record a redemption seen for the first time. ``False``: it was already known."""

        def work(db: sqlite3.Connection) -> bool:
            cursor = db.execute(
                "INSERT INTO redemptions VALUES (?, ?, ?, NULL, ?) "
                "ON CONFLICT (redemption_id) DO NOTHING",
                (redemption_id, reward_id, state, _now()),
            )
            return cursor.rowcount == 1

        return await self._storage.run(work)

    async def owe(self, redemption_id: str, outcome: Outcome) -> LedgerEntry | None:
        """Record the outcome to send to Twitch. Returns the entry as it was before, so the
        caller sees a duplicate completion (state ``done``/``owed``); ``None`` if unknown."""

        def work(db: sqlite3.Connection) -> LedgerEntry | None:
            before = _entry(db, redemption_id)
            if before is not None and before.state in ("triggered", "ignored"):
                db.execute(
                    "UPDATE redemptions SET state = 'owed', outcome = ?, updated_at = ? "
                    "WHERE redemption_id = ?",
                    (outcome, _now(), redemption_id),
                )
            return before

        return await self._storage.run(work)

    async def done(self, redemption_id: str) -> None:
        def work(db: sqlite3.Connection) -> None:
            db.execute(
                "UPDATE redemptions SET state = 'done', updated_at = ? WHERE redemption_id = ?",
                (_now(), redemption_id),
            )

        await self._storage.run(work)

    async def get(self, redemption_id: str) -> LedgerEntry | None:
        return await self._storage.run(lambda db: _entry(db, redemption_id))

    async def owed(self) -> list[LedgerEntry]:
        """Outcomes Twitch hasn't confirmed yet, e.g. because the connection was down."""

        def work(db: sqlite3.Connection) -> list[LedgerEntry]:
            rows = db.execute(
                "SELECT redemption_id, reward_id, state, outcome FROM redemptions "
                "WHERE state = 'owed' ORDER BY updated_at"
            ).fetchall()
            return [_row(row) for row in rows]

        return await self._storage.run(work)

    async def forget_older_than(self, days: int) -> int:
        """Delete finished redemptions older than ``days``. Returns how many."""
        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat()

        def work(db: sqlite3.Connection) -> int:
            return db.execute(
                "DELETE FROM redemptions WHERE state IN ('done', 'ignored') AND updated_at < ?",
                (cutoff,),
            ).rowcount

        return await self._storage.run(work)


def _entry(db: sqlite3.Connection, redemption_id: str) -> LedgerEntry | None:
    row = db.execute(
        "SELECT redemption_id, reward_id, state, outcome FROM redemptions WHERE redemption_id = ?",
        (redemption_id,),
    ).fetchone()
    return None if row is None else _row(row)


def _row(row: tuple[str, str, str, str | None]) -> LedgerEntry:
    return LedgerEntry(
        redemption_id=row[0],
        reward_id=row[1],
        state=cast(RedemptionState, row[2]),
        outcome=cast(Outcome | None, row[3]),
    )


def _args(text: str) -> dict[str, str]:
    value: object = json.loads(text)
    if not isinstance(value, dict):
        return {}
    return {str(k): str(v) for k, v in cast(dict[object, object], value).items()}


def _now() -> str:
    return datetime.now(UTC).isoformat()
