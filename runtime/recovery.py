"""Recovery after restart / crash (HARNESS.md §16, H07).

Calls left in DISPATCHING/DISPATCHED/UNKNOWN are reconciled through the
resource's optional ``reconcile`` hook.  A successful reconcile restores a
structured result + verification into a new observation; unknown side effects
are never retried blindly and are dead-lettered after three attempts.
"""

from __future__ import annotations

from typing import Any

from runtime.clock import Clock
from runtime.errors import HarnessError
from runtime.registry import Registry
from runtime.resources import ResourceContext
from runtime.scheduler import Scheduler
from runtime.tasks import TaskStore

__all__ = ["Recovery"]


class Recovery:
    def __init__(
        self,
        store: TaskStore,
        registry: Registry,
        clock: Clock,
        scheduler: Scheduler,
        *,
        config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store
        self.registry = registry
        self.clock = clock
        self.scheduler = scheduler
        self.config = config or {}

    # ------------------------------------------------------------------
    def scan(self) -> list[dict[str, Any]]:
        return self.store.outbox_rows(["DISPATCHING", "DISPATCHED", "STOP_REQUESTED", "UNKNOWN"])

    def run(self) -> dict[str, Any]:
        summary: dict[str, Any] = {"reconciled": [], "unknown": [], "running": [], "dead_letter": []}
        for intent in self.scan():
            task = self.store.get_task(intent["task_id"])
            if task is None or task["status"] in {"COMPLETED", "FAILED", "CANCELLED"}:
                continue
            classification = self._classify(intent)
            status = classification["status"]

            if task["status"] == "CANCELLING":
                if status in {"succeeded", "failed", "stopped"}:
                    self._record_reconciled(intent, classification)
                    self._complete_cancellation(intent["task_id"])
                    self.scheduler.clear_resource_blocks(intent["call_id"])
                    summary["reconciled"].append(intent["call_id"])
                else:
                    summary["unknown"].append(intent["call_id"])
                continue

            if task["status"] != "RECOVERING":
                self.store.set_task_status(intent["task_id"], "RECOVERING")

            if status == "still_running":
                summary["running"].append(intent["call_id"])
                self.store.set_task_status(intent["task_id"], "WAITING_TOOL")
                continue

            if status in {"succeeded", "failed"}:
                self._record_reconciled(intent, classification)
                self.scheduler.clear_resource_blocks(intent["call_id"])
                summary["reconciled"].append(intent["call_id"])
                if self.store.require_task(intent["task_id"])["status"] == "RECOVERING":
                    self.store.set_task_status(intent["task_id"], "READY")
                continue

            # unknown: never retry blindly; dead-letter after 3 reconciliations.
            self.store.commit(
                intent["task_id"],
                "call_unknown",
                {"call_id": intent["call_id"], "step_id": intent["step_id"], "error": "reconcile_unknown"},
            )
            attempts = self.store.db.conn.execute(
                "SELECT COUNT(*) AS n FROM events WHERE task_id = ? AND type = 'call_unknown' AND json_extract(data, '$.payload.call_id') = ?",
                (intent["task_id"], intent["call_id"]),
            ).fetchone()["n"]
            if attempts >= 3:
                summary["dead_letter"].append(intent["call_id"])
                self.store.set_task_status(intent["task_id"], "BLOCKED", reason="unknown_side_effect dead-letter")
            else:
                summary["unknown"].append(intent["call_id"])
                self.store.set_task_status(intent["task_id"], "BLOCKED", reason="unknown side effect")
        return summary

    # ------------------------------------------------------------------
    def _classify(self, intent: dict[str, Any]) -> dict[str, Any]:
        try:
            capability = self.registry.capability(intent["capability"], intent["capability_version"])
            function = self.registry.resources.executor(intent["capability"])
            module = __import__(function.__module__, fromlist=["reconcile"])
            reconcile = getattr(module, "reconcile", None)
            if reconcile is None:
                return {"status": "unknown"}
            context = ResourceContext(
                project_root=self.registry.resources.project_root,
                data_dir=self.registry.resources.data_dir,
                config={
                    **self.config,
                    "mode": self.config.get("resources", {}).get("mode", "real"),
                    "idempotency_key": intent["idempotency_key"],
                },
            )
            result = reconcile(intent["arguments"], context)
            if not isinstance(result, dict):
                return {"status": "unknown"}
            status = result.get("status")
            if status in {"succeeded", "failed", "still_running", "stopped", "unknown", "stopped_unconfirmed"}:
                payload = {
                    "status": "unknown" if status == "stopped_unconfirmed" else status,
                    "data": result.get("data", {}),
                    "verification": result.get("verification"),
                    "capability": capability,
                }
                return payload
        except HarnessError:
            return {"status": "unknown"}
        except Exception:
            return {"status": "unknown"}
        return {"status": "unknown"}

    def _record_reconciled(self, intent: dict[str, Any], classification: dict[str, Any]) -> None:
        status = classification["status"]
        if status not in {"succeeded", "failed", "stopped"}:
            return
        reconciled = self.store.commit(
            intent["task_id"],
            "call_reconciled",
            {
                "call_id": intent["call_id"],
                "step_id": intent["step_id"],
                "status": status,
                "method": "resource_reconcile",
            },
        )
        if status == "stopped":
            self.store.commit(
                intent["task_id"],
                "call_result",
                {
                    "call_id": intent["call_id"],
                    "step_id": intent["step_id"],
                    "status": "stopped",
                    "data": {},
                    "verification": None,
                    "error": "stopped",
                    "observation_id": None,
                },
            )
            return
        capability = classification.get("capability") or self.registry.capability(
            intent["capability"], intent["capability_version"]
        )
        resource = self.registry.resources.resource_for_capability(intent["capability"])
        observation_id = f"obs_reconcile_{intent['call_id']}"
        call_event = self.store.commit(
            intent["task_id"],
            "call_result",
            {
                "call_id": intent["call_id"],
                "step_id": intent["step_id"],
                "status": status,
                "data": classification.get("data", {}),
                "verification": classification.get("verification"),
                "error": None,
                "observation_id": observation_id,
            },
        )
        revision = self.store.require_task(intent["task_id"])["revision"]
        observation = {
            "id": observation_id,
            "source": intent["capability"],
            "source_event_ids": [reconciled["event_id"], call_event["event_id"]],
            "observed_at": self.clock.now_iso(),
            "revision": revision,
            "trust": "tool_output" if capability["execution"]["effect"] != "read" else "local_state",
            "resource": {
                "key": (intent.get("resource_keys") or [resource.resource_id])[0],
                "revision": self.store.resource_revision(resource.resource_id),
            },
            "data": classification.get("data", {}),
        }
        if classification.get("verification"):
            observation["verification"] = classification["verification"]
        self.store.commit(intent["task_id"], "observation_recorded", observation)

    # ------------------------------------------------------------------
    def cancel_task(self, task_id: str) -> dict[str, Any]:
        """Cancel pending work and request stop for dispatched work (T13)."""

        task = self.store.require_task(task_id)
        if task["status"] in {"COMPLETED", "FAILED", "CANCELLED"}:
            return {"cancelled": [], "stop_requested": []}
        cancelled = self.scheduler.cancel_pending(task_id)
        dispatched = [
            intent
            for intent in self.store.outbox_rows(["DISPATCHING", "DISPATCHED", "STOP_REQUESTED", "UNKNOWN", "RECONCILING"])
            if intent["task_id"] == task_id
        ]
        if dispatched:
            self.store.set_task_status(task_id, "CANCELLING")
            for intent in dispatched:
                if intent["status"] in {"DISPATCHING", "DISPATCHED"}:
                    self.store.commit(
                        task_id,
                        "call_result",
                        {
                            "call_id": intent["call_id"],
                            "step_id": intent["step_id"],
                            "status": "stop_requested",
                            "data": {},
                            "verification": None,
                            "error": "stop_requested",
                            "observation_id": None,
                        },
                    )
            return {"cancelled": cancelled, "stop_requested": [item["call_id"] for item in dispatched]}
        self.store.set_task_status(task_id, "CANCELLING")
        self._complete_cancellation(task_id)
        return {"cancelled": cancelled, "stop_requested": []}

    def acknowledge_stop(self, call_id: str) -> dict[str, Any]:
        """An executor acknowledged that the call actually stopped."""

        intent = self.store.get_outbox(call_id)
        if intent is None:
            raise HarnessError("schema_invalid", f"unknown call {call_id}")
        if intent["status"] != "STOP_REQUESTED":
            raise HarnessError("schema_invalid", f"call {call_id} is {intent['status']}, not STOP_REQUESTED")
        self.store.commit(
            intent["task_id"],
            "call_result",
            {
                "call_id": call_id,
                "step_id": intent["step_id"],
                "status": "stopped",
                "data": {},
                "verification": None,
                "error": "stopped",
                "observation_id": None,
            },
        )
        task = self.store.require_task(intent["task_id"])
        if task["status"] == "CANCELLING":
            self._complete_cancellation(task["task_id"])
        self.scheduler.clear_resource_blocks(call_id)
        return {"status": "stopped", "call_id": call_id}

    def _complete_cancellation(self, task_id: str) -> bool:
        """Only finalize after every call and step is terminal, atomically."""
        def guard(conn):
            terminal = "('SUCCEEDED','FAILED','SKIPPED','CANCELLED','STOPPED')"
            for table in ("outbox", "steps"):
                pending = conn.execute(
                    f"SELECT 1 FROM {table} WHERE task_id = ? AND status NOT IN {terminal} LIMIT 1",
                    (task_id,),
                ).fetchone()
                if pending:
                    raise HarnessError("stale_context", "cancellation still has unresolved work")
            if self.store.require_task(task_id)["status"] != "CANCELLING":
                raise HarnessError("stale_context", "task is no longer cancelling")
        try:
            self.store.commit(task_id, "task_status_changed", {"status": "CANCELLED"}, before_apply=guard)
            return True
        except HarnessError as exc:
            if exc.code != "stale_context":
                raise
            return False

    # ------------------------------------------------------------------
    def expire_pending_confirmations(self) -> list[str]:
        """Invalidate confirmation tokens on process restart (H07).

        The HMAC secret is in-memory, so a pending proposal from a previous
        process can never be consumed again.  Cancel its question and return the
        task to READY instead of leaving a dead WAITING_USER state.
        """

        rows = self.store.db.conn.execute(
            "SELECT proposal_id, task_id, question_id FROM proposals WHERE status = 'pending'"
        ).fetchall()
        expired: list[str] = []
        for row in rows:
            question = self.store.get_question(row["question_id"]) if row["question_id"] else None
            if question is not None and question["status"] in {"queued", "presented"}:
                self.store.commit(
                    question["task_id"],
                    "question_cancelled",
                    {"question_id": question["question_id"], "version": question["version"], "reason": "restart"},
                )
            with self.store.db.transaction() as conn:
                conn.execute(
                    "UPDATE proposals SET status = 'expired' WHERE proposal_id = ? AND status = 'pending'",
                    (row["proposal_id"],),
                )
            task = self.store.get_task(row["task_id"])
            if task is not None and task["status"] == "WAITING_USER" and not self.store.open_questions(row["task_id"]):
                self.store.set_task_status(row["task_id"], "READY")
            expired.append(row["proposal_id"])
        return expired
