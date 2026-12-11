"""SQLite persistence for the Harness.

The journal is append-only (triggers reject UPDATE/DELETE).  A single global
write lock serialises commits; per-task ordering follows from ``task_revision``.
This module contains storage plumbing only — no business rules.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

__all__ = ["Database", "SCHEMA_SQL", "next_id"]

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE NOT NULL,
    task_id TEXT,
    type TEXT NOT NULL,
    revision_after INTEGER,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id, seq);

CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'event journal is append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'event journal is append-only'); END;

CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    goal TEXT NOT NULL,
    status TEXT NOT NULL,
    revision INTEGER NOT NULL,
    created_by_turn_id TEXT,
    derived_from_task_id TEXT,
    acceptance_criteria TEXT NOT NULL,
    criteria_results TEXT NOT NULL DEFAULT '[]',
    facts TEXT NOT NULL DEFAULT '[]',
    budget TEXT NOT NULL,
    completion_source TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS turns (
    turn_id TEXT PRIMARY KEY,
    text_raw TEXT NOT NULL,
    text_normalized TEXT NOT NULL,
    explicit_target TEXT,
    asr TEXT,
    created_at TEXT NOT NULL,
    routed INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS segments (
    segment_id TEXT PRIMARY KEY,
    turn_id TEXT NOT NULL,
    ord INTEGER NOT NULL,
    source TEXT NOT NULL,
    explicit_target TEXT,
    UNIQUE(turn_id, ord)
);

CREATE TABLE IF NOT EXISTS questions (
    question_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    task_id TEXT,
    turn_id TEXT,
    segment_id TEXT,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    purpose TEXT NOT NULL,
    text TEXT NOT NULL,
    missing_fields TEXT NOT NULL DEFAULT '[]',
    argument_context TEXT,
    choices TEXT NOT NULL DEFAULT '[]',
    allow_free_text INTEGER NOT NULL DEFAULT 0,
    proposal_id TEXT,
    candidate_task_ids TEXT NOT NULL DEFAULT '[]',
    created_revision INTEGER,
    answered_by_turn_id TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_questions_task ON questions(task_id, status);

CREATE TABLE IF NOT EXISTS proposals (
    proposal_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    question_id TEXT,
    skill_id TEXT NOT NULL,
    call TEXT NOT NULL,
    arguments_hash TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    registry_version TEXT NOT NULL,
    authorization_revision INTEGER NOT NULL,
    expires_at TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS steps (
    step_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    status TEXT NOT NULL,
    capability TEXT NOT NULL,
    depends_on TEXT NOT NULL DEFAULT '[]',
    result_ref TEXT,
    call_id TEXT
);

CREATE TABLE IF NOT EXISTS outbox (
    intent_id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    call_id TEXT NOT NULL,
    step_id TEXT NOT NULL,
    capability TEXT NOT NULL,
    capability_version TEXT NOT NULL,
    arguments TEXT NOT NULL,
    skill_id TEXT,
    status TEXT NOT NULL,
    idempotency_key TEXT UNIQUE NOT NULL,
    resource_keys TEXT NOT NULL DEFAULT '[]',
    meta TEXT NOT NULL DEFAULT '{}',
    attempt INTEGER NOT NULL DEFAULT 1,
    retry_policy TEXT NOT NULL DEFAULT 'none',
    max_attempts INTEGER NOT NULL DEFAULT 1,
    lease_owner TEXT,
    lease_until TEXT,
    dispatch_event_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_outbox_status ON outbox(status, intent_id);

CREATE TABLE IF NOT EXISTS observations (
    obs_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    source TEXT NOT NULL,
    source_event_ids TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    revision INTEGER NOT NULL,
    trust TEXT NOT NULL,
    resource_key TEXT,
    resource_revision INTEGER,
    verification TEXT,
    derived_from TEXT,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_observations_task ON observations(task_id, revision);

CREATE TABLE IF NOT EXISTS memory (
    memory_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    scope TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    source_event_ids TEXT NOT NULL,
    supersedes TEXT,
    undo_available INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    label TEXT NOT NULL,
    outcome TEXT NOT NULL,
    message TEXT NOT NULL,
    delivered INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    data TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS snapshots_no_update BEFORE UPDATE ON snapshots
BEGIN SELECT RAISE(ABORT, 'snapshots are immutable'); END;
CREATE TRIGGER IF NOT EXISTS snapshots_no_delete BEFORE DELETE ON snapshots
BEGIN SELECT RAISE(ABORT, 'snapshots are immutable'); END;

CREATE TABLE IF NOT EXISTS requests (
    request_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    registry_version TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS requests_no_update BEFORE UPDATE ON requests
BEGIN SELECT RAISE(ABORT, 'root requests are immutable'); END;

CREATE TABLE IF NOT EXISTS resource_versions (
    resource_id TEXT PRIMARY KEY,
    revision INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resource_blocks (
    resource_key TEXT PRIMARY KEY,
    call_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def next_id(conn: sqlite3.Connection, name: str, *, prefix: str, width: int = 0) -> str:
    """Allocate a monotonic identifier inside the caller's transaction."""

    key = f"counter.{name}"
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    number = int(row[0]) + 1 if row else 1
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(number)),
    )
    digits = str(number).rjust(width, "0") if width else str(number)
    return f"{prefix}{digits}"


class Database:
    """Thin transactional wrapper around one SQLite file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None, timeout=30)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA_SQL)

    @property
    def conn(self) -> sqlite3.Connection:
        return self._conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def close(self) -> None:
        with self._lock:
            self._conn.close()
