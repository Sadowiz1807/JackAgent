"""Task store and the single write gate (HARNESS.md §5, §15).

Every state change goes through :meth:`TaskStore.commit` /
:meth:`TaskStore.commit_batch`.  Commits are serialised, stamp the next
``task_revision``, append immutable events and apply derived state in one
SQLite transaction.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Sequence

from runtime.clock import Clock
from runtime.errors import HarnessError, error
from runtime.eventlog import EventLog, is_task_affecting
from runtime.store import Database, next_id

__all__ = ["TaskStore", "EventSpec", "TASK_STATUSES", "TERMINAL_STATUSES", "ALLOWED_TRANSITIONS"]

TASK_STATUSES = (
    "CREATED",
    "READY",
    "RUNNING",
    "WAITING_TOOL",
    "WAITING_USER",
    "BLOCKED",
    "RECOVERING",
    "CANCELLING",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
)

TERMINAL_STATUSES = frozenset({"COMPLETED", "FAILED", "CANCELLED"})

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "CREATED": frozenset({"READY", "WAITING_USER", "RUNNING", "BLOCKED", "CANCELLED", "FAILED"}),
    "READY": frozenset({"RUNNING", "WAITING_USER", "WAITING_TOOL", "BLOCKED", "COMPLETED", "CANCELLED", "FAILED"}),
    "RUNNING": frozenset({"READY", "WAITING_TOOL", "WAITING_USER", "BLOCKED", "COMPLETED", "FAILED", "CANCELLING"}),
    "WAITING_TOOL": frozenset({"READY", "RUNNING", "WAITING_USER", "BLOCKED", "COMPLETED", "FAILED", "RECOVERING", "CANCELLING", "CANCELLED"}),
    "WAITING_USER": frozenset({"READY", "RUNNING", "WAITING_TOOL", "BLOCKED", "CANCELLED", "FAILED"}),
    "BLOCKED": frozenset({"READY", "RUNNING", "WAITING_USER", "RECOVERING", "CANCELLED", "FAILED"}),
    "RECOVERING": frozenset({"READY", "WAITING_USER", "WAITING_TOOL", "BLOCKED", "FAILED", "CANCELLED", "COMPLETED"}),
    "CANCELLING": frozenset({"CANCELLED", "FAILED"}),
    "COMPLETED": frozenset(),
    "FAILED": frozenset(),
    "CANCELLED": frozenset(),
}


@dataclass(frozen=True)
class EventSpec:
    type: str
    payload: dict[str, Any]
    turn_id: str | None = None
    causation_id: str | None = None
    payload_version: int = 1
    task_affecting: bool | None = None


class TaskStore:
    def __init__(self, db: Database, clock: Clock) -> None:
        self.db = db
        self.clock = clock
        self.log = EventLog(db, clock)

    # ------------------------------------------------------------------
    # Write gate
    # ------------------------------------------------------------------
    def commit(
        self,
        task_id: str | None,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        turn_id: str | None = None,
        causation_id: str | None = None,
        payload_version: int = 1,
        task_affecting: bool | None = None,
        before_apply: Callable[[sqlite3.Connection], None] | None = None,
    ) -> dict[str, Any]:
        spec = EventSpec(event_type, payload or {}, turn_id, causation_id, payload_version, task_affecting)
        events = self.commit_batch(task_id, [spec], before_apply=before_apply)
        return events[0]

    def commit_batch(
        self,
        task_id: str | None,
        specs: Sequence[EventSpec],
        *,
        expected_revision: int | None = None,
        question_versions: dict[str, int] | None = None,
        resource_revisions: dict[str, int] | None = None,
        causation_id: str | None = None,
        turn_id: str | None = None,
        before_apply: Callable[[sqlite3.Connection], None] | None = None,
    ) -> list[dict[str, Any]]:
        """Commit a batch atomically.  Raises ``stale_context`` when the
        expected revision/question/resource versions no longer hold (R5)."""

        if not specs:
            raise ValueError("commit_batch requires at least one event")
        with self.db.transaction() as conn:
            row = conn.execute("SELECT revision, status FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if task_id is not None and row is None and specs[0].type != "task_created":
                raise error("schema_invalid", f"unknown task {task_id}")
            if expected_revision is not None:
                current = row["revision"] if row else 0
                if row is None or current != expected_revision:
                    raise error(
                        "stale_context",
                        f"task revision moved from {expected_revision} to {current if row else 'missing'}",
                    )
            for question_id, version in (question_versions or {}).items():
                q = conn.execute("SELECT version FROM questions WHERE question_id = ?", (question_id,)).fetchone()
                if q is None or q["version"] != version:
                    raise error("stale_context", f"question {question_id} version changed")
            for resource_id, revision in (resource_revisions or {}).items():
                r = conn.execute(
                    "SELECT revision FROM resource_versions WHERE resource_id = ?", (resource_id,)
                ).fetchone()
                current = r["revision"] if r else 0
                if current != revision:
                    raise error("stale_context", f"resource {resource_id} revision changed")
            if before_apply is not None:
                before_apply(conn)

            revision = row["revision"] if row else 0
            stamped: list[dict[str, Any]] = []
            for spec in specs:
                affecting = (
                    spec.task_affecting
                    if spec.task_affecting is not None
                    else is_task_affecting(spec.type, task_id)
                )
                next_revision = revision + 1 if affecting else None
                event = self.log.stamp(
                    conn,
                    event_type=spec.type,
                    task_id=task_id,
                    turn_id=spec.turn_id or turn_id,
                    causation_id=spec.causation_id or causation_id,
                    revision_after=next_revision,
                    payload=spec.payload,
                    payload_version=spec.payload_version,
                )
                self.log.append(conn, event)
                if affecting:
                    revision = next_revision  # type: ignore[assignment]
                self.apply_effects(conn, event)
                stamped.append(event)
            if task_id is not None and revision != (row["revision"] if row else 0):
                conn.execute(
                    "UPDATE tasks SET revision = ?, updated_at = ? WHERE task_id = ?",
                    (revision, self.clock.now_iso(), task_id),
                )
            return stamped

    # ------------------------------------------------------------------
    # Derived state (only called from inside commit transaction)
    # ------------------------------------------------------------------
    def apply_effects(self, conn: sqlite3.Connection, event: dict[str, Any]) -> None:
        event_type = event["type"]
        payload = event["payload"]
        task_id = event["task_id"]
        now = event["timestamp_utc"]

        if event_type == "task_created":
            conn.execute(
                """INSERT INTO tasks(task_id, label, goal, status, revision, created_by_turn_id,
                                     derived_from_task_id, acceptance_criteria, criteria_results, facts,
                                     budget, created_at, updated_at)
                   VALUES(?, ?, ?, ?, 0, ?, ?, ?, '[]', ?, ?, ?, ?)""",
                (
                    task_id,
                    payload["label"],
                    payload["goal"],
                    payload.get("status", "READY"),
                    payload.get("created_by_turn_id"),
                    payload.get("derived_from_task_id"),
                    json.dumps(payload["acceptance_criteria"], ensure_ascii=False),
                    json.dumps(payload.get("facts", []), ensure_ascii=False),
                    json.dumps(payload["budget"], ensure_ascii=False, sort_keys=True),
                    now,
                    now,
                ),
            )
            return

        if event_type == "task_status_changed":
            self._set_status(conn, task_id, payload["status"], now)
        elif event_type == "task_updated":
            columns = []
            values: list[Any] = []
            for key in ("facts", "acceptance_criteria", "criteria_results", "budget"):
                if key in payload:
                    columns.append(f"{key} = ?")
                    values.append(json.dumps(payload[key], ensure_ascii=False))
            if columns:
                values.append(now)
                values.append(task_id)
                conn.execute(f"UPDATE tasks SET {', '.join(columns)}, updated_at = ? WHERE task_id = ?", values)
        elif event_type == "budget_granted":
            task = self.get_task(task_id)
            budget = dict(task["budget"]) if task else {}
            budget["model_steps_remaining"] = budget.get("model_steps_remaining", 0) + int(payload.get("model_steps", 0))
            budget["tool_calls_remaining"] = budget.get("tool_calls_remaining", 0) + int(payload.get("tool_calls", 0))
            conn.execute(
                "UPDATE tasks SET budget = ?, updated_at = ? WHERE task_id = ?",
                (json.dumps(budget, ensure_ascii=False, sort_keys=True), now, task_id),
            )
        elif event_type in {"question_asked", "routing_question_asked"}:
            question = payload
            conn.execute(
                """INSERT INTO questions(question_id, kind, task_id, turn_id, segment_id, version, status,
                                          purpose, text, missing_fields, argument_context, choices,
                                          allow_free_text, proposal_id, candidate_task_ids,
                                          created_revision, answered_by_turn_id, updated_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    question["question_id"],
                    question["kind"],
                    question["task_id"],
                    question["turn_id"],
                    question["segment_id"],
                    question["version"],
                    question["status"],
                    question["purpose"],
                    question["text"],
                    json.dumps(question["missing_fields"], ensure_ascii=False),
                    json.dumps(question["argument_context"], ensure_ascii=False) if question["argument_context"] else None,
                    json.dumps(question["choices"], ensure_ascii=False),
                    1 if question["allow_free_text"] else 0,
                    question["proposal_id"],
                    json.dumps(question["candidate_task_ids"], ensure_ascii=False),
                    question["created_revision"],
                    question["answered_by_turn_id"],
                    now,
                ),
            )
        elif event_type in {"question_answered", "question_superseded", "question_cancelled"}:
            question_id = payload["question_id"]
            status = {
                "question_answered": "answered",
                "question_superseded": "superseded",
                "question_cancelled": "cancelled",
            }[event_type]
            q = conn.execute("SELECT version FROM questions WHERE question_id = ?", (question_id,)).fetchone()
            if q is None:
                raise error("schema_invalid", f"unknown question {question_id}")
            if payload.get("version") is not None and int(payload["version"]) != q["version"]:
                raise error("stale_context", f"question {question_id} version mismatch")
            conn.execute(
                "UPDATE questions SET status = ?, answered_by_turn_id = ?, updated_at = ? WHERE question_id = ?",
                (status, payload.get("answered_by_turn_id"), now, question_id),
            )
        elif event_type == "call_queued":
            conn.execute(
                """INSERT INTO steps(step_id, task_id, status, capability, depends_on, result_ref, call_id)
                   VALUES(?, ?, 'QUEUED', ?, ?, NULL, ?)""",
                (
                    payload["step_id"],
                    task_id,
                    payload["capability"],
                    json.dumps(payload.get("depends_on", []), ensure_ascii=False),
                    payload["call_id"],
                ),
            )
            conn.execute(
                """INSERT INTO outbox(task_id, call_id, step_id, capability, capability_version, arguments,
                                      skill_id, status, idempotency_key, resource_keys, meta, attempt,
                                      retry_policy, max_attempts, created_at, updated_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?, 'QUEUED', ?, ?, ?, 1, ?, ?, ?, ?)""",
                (
                    task_id,
                    payload["call_id"],
                    payload["step_id"],
                    payload["capability"],
                    payload["capability_version"],
                    json.dumps(payload["arguments"], ensure_ascii=False, sort_keys=True),
                    payload.get("skill_id"),
                    payload["idempotency_key"],
                    json.dumps(payload.get("resource_keys", []), ensure_ascii=False),
                    json.dumps(payload.get("meta", {}), ensure_ascii=False, sort_keys=True),
                    payload.get("retry_policy", "none"),
                    int(payload.get("max_attempts", 1)),
                    now,
                    now,
                ),
            )
        elif event_type == "call_dispatched":
            conn.execute(
                "UPDATE steps SET status = 'DISPATCHED' WHERE step_id = ? AND status IN ('QUEUED','DISPATCHING')",
                (payload["step_id"],),
            )
            conn.execute(
                "UPDATE outbox SET status = 'DISPATCHED', dispatch_event_id = ?, updated_at = ? WHERE call_id = ?",
                (event["event_id"], now, payload["call_id"]),
            )
        elif event_type == "call_result":
            result_status = payload.get("status")
            status = {
                "succeeded": "SUCCEEDED",
                "failed": "FAILED",
                "timeout": "FAILED",
                "cancelled": "CANCELLED",
                "skipped": "SKIPPED",
                "stop_requested": "STOP_REQUESTED",
                "stopped": "STOPPED",
            }.get(result_status, "FAILED")
            conn.execute(
                "UPDATE steps SET status = ?, result_ref = ? WHERE step_id = ?",
                (status, payload.get("observation_id"), payload["step_id"]),
            )
            conn.execute(
                "UPDATE outbox SET status = ?, updated_at = ? WHERE call_id = ?",
                (status, now, payload["call_id"]),
            )
        elif event_type == "call_unknown":
            conn.execute("UPDATE steps SET status = 'UNKNOWN' WHERE step_id = ?", (payload["step_id"],))
            conn.execute("UPDATE outbox SET status = 'UNKNOWN', updated_at = ? WHERE call_id = ?", (now, payload["call_id"]))
        elif event_type == "call_reconciled":
            status = payload.get("status", "unknown")
            mapped = "SUCCEEDED" if status == "succeeded" else "FAILED" if status == "failed" else "RECONCILING"
            conn.execute("UPDATE steps SET status = ? WHERE step_id = ?", (mapped, payload["step_id"]))
            conn.execute("UPDATE outbox SET status = ?, updated_at = ? WHERE call_id = ?", (mapped, now, payload["call_id"]))
        elif event_type == "observation_recorded":
            observation = payload
            resource = observation.get("resource")
            conn.execute(
                """INSERT INTO observations(obs_id, task_id, source, source_event_ids, observed_at, revision,
                                             trust, resource_key, resource_revision, verification, derived_from, data)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    observation["id"],
                    task_id,
                    observation["source"],
                    json.dumps(observation["source_event_ids"], ensure_ascii=False),
                    observation["observed_at"],
                    observation["revision"],
                    observation["trust"],
                    resource["key"] if resource else None,
                    resource["revision"] if resource else None,
                    json.dumps(observation["verification"], ensure_ascii=False) if observation.get("verification") else None,
                    json.dumps(observation.get("derived_from"), ensure_ascii=False) if observation.get("derived_from") else None,
                    json.dumps(observation["data"], ensure_ascii=False, sort_keys=True),
                ),
            )
        elif event_type == "notification_queued":
            conn.execute(
                """INSERT INTO notifications(notification_id, task_id, label, outcome, message, delivered, created_at, payload)
                   VALUES(?, ?, ?, ?, ?, 0, ?, ?)""",
                (
                    payload["notification_id"],
                    task_id,
                    payload["label"],
                    payload["outcome"],
                    payload["message"],
                    now,
                    json.dumps(payload.get("payload", {}), ensure_ascii=False),
                ),
            )
        elif event_type == "notification_delivered":
            conn.execute(
                "UPDATE notifications SET delivered = 1 WHERE notification_id = ?", (payload["notification_id"],)
            )
        elif event_type == "task_completed_by_harness":
            self._set_status(conn, task_id, "COMPLETED", now)
            conn.execute(
                "UPDATE tasks SET completion_source = ? WHERE task_id = ?",
                (payload.get("completion_source", "harness_auto"), task_id),
            )
        elif event_type == "decision_committed":
            if payload.get("status"):
                self._set_status(conn, task_id, payload["status"], now)
        elif event_type == "memory_proposed":
            memory = payload
            conn.execute(
                """INSERT INTO memory(memory_id, version, kind, status, scope, key, value, source_event_ids,
                                      supersedes, undo_available, created_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    memory["memory_id"],
                    memory["version"],
                    memory["kind"],
                    memory["status"],
                    json.dumps(memory["scope"], ensure_ascii=False, sort_keys=True),
                    memory["key"],
                    json.dumps(memory["value"], ensure_ascii=False),
                    json.dumps(memory["source_event_ids"], ensure_ascii=False),
                    json.dumps(memory.get("supersedes"), ensure_ascii=False) if memory.get("supersedes") else None,
                    1 if memory.get("undo_available", True) else 0,
                    now,
                ),
            )
        elif event_type in {"memory_activated", "memory_reverted"}:
            status = "active" if event_type == "memory_activated" else "reverted"
            conn.execute(
                "UPDATE memory SET status = ? WHERE memory_id = ? AND version = ?",
                (status, payload["memory_id"], int(payload["version"])),
            )
        # turn_received / route_decided / routing_question_* / decision_rejected /
        # finish_rejected / root_requested / model_version_pinned carry no derived state.

    def _set_status(self, conn: sqlite3.Connection, task_id: str, status: str, now: str) -> None:
        if status not in TASK_STATUSES:
            raise error("schema_invalid", f"unknown task status {status}")
        row = conn.execute("SELECT status FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        if row is None:
            raise error("schema_invalid", f"unknown task {task_id}")
        current = row["status"]
        if current == status:
            return
        if status not in ALLOWED_TRANSITIONS[current]:
            raise error("schema_invalid", f"illegal transition {current} -> {status}")
        conn.execute("UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ?", (status, now, task_id))

    # ------------------------------------------------------------------
    # Task helpers
    # ------------------------------------------------------------------
    def get_task(self, task_id: str) -> dict[str, Any] | None:
        row = self.db.conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        if row is None:
            return None
        task = dict(row)
        for key in ("acceptance_criteria", "criteria_results", "facts", "budget"):
            task[key] = json.loads(task[key])
        return task

    def require_task(self, task_id: str) -> dict[str, Any]:
        task = self.get_task(task_id)
        if task is None:
            raise error("schema_invalid", f"unknown task {task_id}")
        return task

    def list_tasks(self, status: str | None = None) -> list[dict[str, Any]]:
        if status:
            rows = self.db.conn.execute("SELECT task_id FROM tasks WHERE status = ? ORDER BY task_id", (status,)).fetchall()
        else:
            rows = self.db.conn.execute("SELECT task_id FROM tasks ORDER BY task_id").fetchall()
        return [self.get_task(row["task_id"]) for row in rows]  # type: ignore[misc]

    def create_task(
        self,
        *,
        label: str,
        goal: str,
        acceptance_criteria: Iterable[dict[str, Any]],
        budget: dict[str, Any],
        created_by_turn_id: str | None = None,
        derived_from_task_id: str | None = None,
        turn_id: str | None = None,
        status: str = "READY",
        task_id: str | None = None,
    ) -> dict[str, Any]:
        if task_id is None:
            with self.db.transaction() as conn:
                task_id = next_id(conn, "task", prefix="task_")
        self.commit(
            task_id,
            "task_created",
            {
                "label": label,
                "goal": goal,
                "status": status,
                "acceptance_criteria": list(acceptance_criteria),
                "budget": budget,
                "created_by_turn_id": created_by_turn_id,
                "derived_from_task_id": derived_from_task_id,
            },
            turn_id=turn_id,
            task_affecting=True,
        )
        return self.require_task(task_id)

    def set_task_status(self, task_id: str, status: str, *, reason: str | None = None) -> dict[str, Any]:
        return self.commit(
            task_id,
            "task_status_changed",
            {"status": status, "reason": reason},
        )

    def update_task(self, task_id: str, **fields: Any) -> dict[str, Any]:
        payload = {key: value for key, value in fields.items() if value is not None}
        return self.commit(task_id, "task_updated", payload)

    # ------------------------------------------------------------------
    # Question helpers
    # ------------------------------------------------------------------
    def new_question_id(self, conn: sqlite3.Connection, task_id: str) -> str:
        return next_id(conn, f"q.{task_id}", prefix="q_", width=2)

    def new_routing_question_id(self, conn: sqlite3.Connection) -> str:
        return next_id(conn, "rq", prefix="rq_", width=2)

    def get_question(self, question_id: str) -> dict[str, Any] | None:
        row = self.db.conn.execute("SELECT * FROM questions WHERE question_id = ?", (question_id,)).fetchone()
        if row is None:
            return None
        question = dict(row)
        for key in ("missing_fields", "choices", "candidate_task_ids"):
            question[key] = json.loads(question[key])
        question["argument_context"] = json.loads(question["argument_context"]) if question["argument_context"] else None
        question["allow_free_text"] = bool(question["allow_free_text"])
        return question

    def open_questions(self, task_id: str | None = None, kind: str | None = None) -> list[dict[str, Any]]:
        clauses = ["status IN ('queued','presented')"]
        params: list[Any] = []
        if task_id is not None:
            clauses.append("task_id = ?")
            params.append(task_id)
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        rows = self.db.conn.execute(
            f"SELECT question_id FROM questions WHERE {' AND '.join(clauses)} ORDER BY question_id", params
        ).fetchall()
        return [self.get_question(row["question_id"]) for row in rows]  # type: ignore[misc]

    # ------------------------------------------------------------------
    # Observation / step helpers
    # ------------------------------------------------------------------
    def get_observation(self, observation_id: str) -> dict[str, Any] | None:
        row = self.db.conn.execute("SELECT * FROM observations WHERE obs_id = ?", (observation_id,)).fetchone()
        if row is None:
            return None
        observation = dict(row)
        observation["id"] = observation.pop("obs_id")
        for key in ("source_event_ids", "derived_from"):
            observation[key] = json.loads(observation[key]) if observation[key] else []
        observation["verification"] = json.loads(observation["verification"]) if observation["verification"] else None
        observation["data"] = json.loads(observation["data"])
        if observation["resource_key"] is not None:
            observation["resource"] = {"key": observation["resource_key"], "revision": observation["resource_revision"]}
        return observation

    def observations_for_task(self, task_id: str) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT obs_id FROM observations WHERE task_id = ? ORDER BY rowid", (task_id,)
        ).fetchall()
        return [self.get_observation(row["obs_id"]) for row in rows]  # type: ignore[misc]

    def steps_for_task(self, task_id: str) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT * FROM steps WHERE task_id = ? ORDER BY rowid", (task_id,)).fetchall()
        steps = []
        for row in rows:
            step = dict(row)
            step["depends_on"] = json.loads(step["depends_on"])
            steps.append(step)
        return steps

    def pending_calls(self, task_id: str) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT call_id, capability, status FROM outbox WHERE task_id = ? AND status IN ('QUEUED','DISPATCHING','DISPATCHED','STOP_REQUESTED','UNKNOWN','RECONCILING') ORDER BY intent_id",
            (task_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def outbox_rows(self, statuses: Sequence[str] | None = None) -> list[dict[str, Any]]:
        if statuses:
            marks = ",".join("?" for _ in statuses)
            rows = self.db.conn.execute(
                f"SELECT * FROM outbox WHERE status IN ({marks}) ORDER BY intent_id", statuses
            ).fetchall()
        else:
            rows = self.db.conn.execute("SELECT * FROM outbox ORDER BY intent_id").fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["arguments"] = json.loads(item["arguments"])
            item["resource_keys"] = json.loads(item["resource_keys"])
            item["meta"] = json.loads(item.get("meta") or "{}")
            result.append(item)
        return result

    def get_outbox(self, call_id: str) -> dict[str, Any] | None:
        for item in self.outbox_rows():
            if item["call_id"] == call_id:
                return item
        return None

    # ------------------------------------------------------------------
    # Requests / snapshots
    # ------------------------------------------------------------------
    def persist_request(self, request: dict[str, Any]) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO requests(request_id, task_id, snapshot_id, model_version, registry_version, created_at) VALUES(?, ?, ?, ?, ?, ?)",
                (
                    request["request_id"],
                    request["task_id"],
                    request["snapshot_id"],
                    request["model_version"],
                    request["registry_version"],
                    request["created_at"],
                ),
            )

    def persist_snapshot(self, snapshot: dict[str, Any]) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO snapshots(snapshot_id, task_id, revision, data, created_at) VALUES(?, ?, ?, ?, ?)",
                (
                    snapshot["snapshot_id"],
                    snapshot["task_id"],
                    snapshot["task_revision"],
                    json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
                    self.clock.now_iso(),
                ),
            )

    def load_snapshot(self, snapshot_id: str) -> dict[str, Any] | None:
        row = self.db.conn.execute("SELECT data FROM snapshots WHERE snapshot_id = ?", (snapshot_id,)).fetchone()
        return json.loads(row["data"]) if row else None

    def next_request_id(self) -> str:
        with self.db.transaction() as conn:
            return next_id(conn, "request", prefix="req_", width=3)

    def next_call_id(self) -> str:
        with self.db.transaction() as conn:
            return next_id(conn, "call", prefix="call_", width=3)

    # ------------------------------------------------------------------
    # Resource revisions
    # ------------------------------------------------------------------
    def ensure_resource_version(self, resource_id: str, revision: int = 0) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO resource_versions(resource_id, revision, updated_at) VALUES(?, ?, ?) "
                "ON CONFLICT(resource_id) DO NOTHING",
                (resource_id, revision, self.clock.now_iso()),
            )

    def resource_revision(self, resource_id: str) -> int:
        row = self.db.conn.execute(
            "SELECT revision FROM resource_versions WHERE resource_id = ?", (resource_id,)
        ).fetchone()
        return int(row["revision"]) if row else 0

    def bump_resource_revision(self, resource_id: str) -> int:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT revision FROM resource_versions WHERE resource_id = ?", (resource_id,)
            ).fetchone()
            revision = (int(row["revision"]) if row else 0) + 1
            conn.execute(
                "INSERT INTO resource_versions(resource_id, revision, updated_at) VALUES(?, ?, ?) "
                "ON CONFLICT(resource_id) DO UPDATE SET revision = excluded.revision, updated_at = excluded.updated_at",
                (resource_id, revision, self.clock.now_iso()),
            )
            return revision

    # ------------------------------------------------------------------
    # Budget
    # ------------------------------------------------------------------
    def consume_budget(
        self,
        conn: sqlite3.Connection,
        task_id: str,
        *,
        model_steps: int = 0,
        tool_calls: int = 0,
        research: str | None = None,
        research_bytes: int = 0,
    ) -> None:
        row = conn.execute("SELECT budget FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        if row is None:
            raise error("schema_invalid", f"unknown task {task_id}")
        budget = json.loads(row["budget"])
        if model_steps:
            if budget["model_steps_remaining"] < model_steps:
                raise error("budget_exhausted", "model step budget exhausted")
            budget["model_steps_remaining"] -= model_steps
        if tool_calls:
            if budget["tool_calls_remaining"] < tool_calls:
                raise error("budget_exhausted", "tool call budget exhausted")
            budget["tool_calls_remaining"] -= tool_calls
        if research:
            sub = budget.setdefault("research", {"search_remaining": 1, "fetch_remaining": 3, "bytes_remaining": 600000})
            key = "search_remaining" if research == "search" else "fetch_remaining"
            if sub[key] <= 0 or sub["bytes_remaining"] < research_bytes:
                raise error("budget_exhausted", f"research sub-limit exhausted ({research})")
            sub[key] -= 1
            sub["bytes_remaining"] -= research_bytes
        conn.execute(
            "UPDATE tasks SET budget = ?, updated_at = ? WHERE task_id = ?",
            (json.dumps(budget, ensure_ascii=False, sort_keys=True), self.clock.now_iso(), task_id),
        )

    def grant_budget(self, task_id: str, *, model_steps: int = 0, tool_calls: int = 0, reason: str, granted_by: str) -> dict[str, Any]:
        return self.commit(
            task_id,
            "budget_granted",
            {
                "model_steps": model_steps,
                "tool_calls": tool_calls,
                "reason": reason,
                "granted_by": granted_by,
            },
        )
