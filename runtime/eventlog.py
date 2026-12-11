"""Append-only event journal (HARNESS.md §4).

Events are never updated or deleted; SQLite triggers enforce that invariant.
All writes go through ``TaskStore.commit()`` — this module only stamps and
reads events.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable

from contracts.schema import validate_schema
from runtime.clock import Clock
from runtime.store import Database, next_id

__all__ = ["EventLog", "NON_TASK_AFFECTING", "is_task_affecting"]

# HARNESS §5 R2: these do not bump task_revision.
NON_TASK_AFFECTING = frozenset(
    {
        "notification_delivered",
        "model_version_pinned",
        "memory_proposed",
        "memory_activated",
        "memory_reverted",
        "routing_question_asked",
        "routing_question_answered",
    }
)


def is_task_affecting(event_type: str, task_id: str | None) -> bool:
    if task_id is None:
        return False
    return event_type not in NON_TASK_AFFECTING


class EventLog:
    def __init__(self, db: Database, clock: Clock) -> None:
        self.db = db
        self.clock = clock

    # -- write ---------------------------------------------------------
    def stamp(
        self,
        conn: sqlite3.Connection,
        *,
        event_type: str,
        task_id: str | None,
        turn_id: str | None,
        causation_id: str | None,
        revision_after: int | None,
        payload: dict[str, Any],
        payload_version: int = 1,
    ) -> dict[str, Any]:
        event = {
            "schema_version": "event/1.0",
            "event_id": next_id(conn, "event", prefix="evt_", width=6),
            "type": event_type,
            "task_id": task_id,
            "turn_id": turn_id,
            "causation_id": causation_id,
            "timestamp_utc": self.clock.now_iso(),
            "revision_after": revision_after,
            "payload_version": payload_version,
            "payload": payload,
        }
        validate_schema(event, "event-1.0")
        return event

    def append(self, conn: sqlite3.Connection, event: dict[str, Any]) -> None:
        conn.execute(
            "INSERT INTO events(event_id, task_id, type, revision_after, data) VALUES(?, ?, ?, ?, ?)",
            (
                event["event_id"],
                event["task_id"],
                event["type"],
                event["revision_after"],
                json.dumps(event, ensure_ascii=False, sort_keys=True),
            ),
        )

    # -- read ----------------------------------------------------------
    def get(self, event_id: str) -> dict[str, Any] | None:
        row = self.db.conn.execute("SELECT data FROM events WHERE event_id = ?", (event_id,)).fetchone()
        return json.loads(row["data"]) if row else None

    def exists(self, event_id: str) -> bool:
        return self.db.conn.execute("SELECT 1 FROM events WHERE event_id = ?", (event_id,)).fetchone() is not None

    def for_task(self, task_id: str) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT data FROM events WHERE task_id = ? ORDER BY seq", (task_id,)).fetchall()
        return [json.loads(row["data"]) for row in rows]

    def all(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT data FROM events ORDER BY seq").fetchall()
        return [json.loads(row["data"]) for row in rows]

    def of_type(self, *types: str) -> list[dict[str, Any]]:
        marks = ",".join("?" for _ in types)
        rows = self.db.conn.execute(f"SELECT data FROM events WHERE type IN ({marks}) ORDER BY seq", types).fetchall()
        return [json.loads(row["data"]) for row in rows]

    def last_for_task(self, task_id: str, limit: int = 8) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT data FROM events WHERE task_id = ? ORDER BY seq DESC LIMIT ?", (task_id, limit)
        ).fetchall()
        return [json.loads(row["data"]) for row in reversed(rows)]

    def count(self) -> int:
        return int(self.db.conn.execute("SELECT COUNT(*) AS n FROM events").fetchone()["n"])

    def event_ids(self) -> Iterable[str]:
        rows = self.db.conn.execute("SELECT event_id FROM events ORDER BY seq").fetchall()
        return [row["event_id"] for row in rows]
