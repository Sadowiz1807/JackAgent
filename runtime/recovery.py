"""Recovery after restart / crash (HARNESS.md §16).

Calls left in DISPATCHING/DISPATCHED are reconciled through the resource's
optional ``reconcile`` hook.  Unknown side effects are never retried blindly:
after three failed reconciliations the call is dead-lettered and the task is
blocked for the user.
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
        summary: dict[str, Any] = {"reconciled": [], "unknown": [], "dead_letter": []}
        for intent in self.scan():
            task = self.store.get_task(intent["task_id"])
            if task is None or task["status"] in {"COMPLETED", "FAILED", "CANCELLED"}:
                continue
            if task["status"] == "CANCELLING":
                classification = self._classify(intent)
                if classification in {"succeeded", "failed"}:
                    self.store.commit(
                        intent["task_id"],
                        "call_reconciled",
                        {
                            "call_id": intent["call_id"],
                            "step_id": intent["step_id"],
                            "status": classification,
                            "method": "resource_reconcile",
                        },
                    )
                    self.store.set_task_status(intent["task_id"], "CANCELLED")
                    summary["reconciled"].append(intent["call_id"])
                else:
                    summary["unknown"].append(intent["call_id"])
                continue
            if task["status"] != "RECOVERING":
                self.store.set_task_status(intent["task_id"], "RECOVERING")
            classification = self._classify(intent)
            self.store.commit(
                intent["task_id"],
                "call_reconciled",
                {
                    "call_id": intent["call_id"],
                    "step_id": intent["step_id"],
                    "status": classification,
                    "method": "resource_reconcile" if classification != "unknown" else "none",
                },
            )
            if classification in {"succeeded", "failed"}:
                summary["reconciled"].append(intent["call_id"])
                if self.store.require_task(intent["task_id"])["status"] == "RECOVERING":
                    self.store.set_task_status(intent["task_id"], "READY")
            else:
                attempts = self.store.db.conn.execute(
                    "SELECT COUNT(*) AS n FROM events WHERE task_id = ? AND type = 'call_reconciled' AND json_extract(data, '$.payload.call_id') = ?",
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
    def _classify(self, intent: dict[str, Any]) -> str:
        try:
            capability = self.registry.capability(intent["capability"], intent["capability_version"])
            function = self.registry.resources.executor(intent["capability"])
            reconcile = getattr(function.__module__, "reconcile", None)
            if reconcile is None:
                # Fall back to the module attribute lookup (imported modules are cached).
                module = __import__(function.__module__, fromlist=["reconcile"])
                reconcile = getattr(module, "reconcile", None)
            if reconcile is None:
                return "unknown"
            context = ResourceContext(
                project_root=self.registry.resources.project_root,
                data_dir=self.registry.resources.data_dir,
                config={**self.config, "idempotency_key": intent["idempotency_key"]},
            )
            result = reconcile(intent["arguments"], context)
            status = result.get("status") if isinstance(result, dict) else None
            if status in {"succeeded", "failed", "still_running", "unknown"}:
                return "unknown" if status == "still_running" else status
        except HarnessError:
            return "unknown"
        except Exception:
            return "unknown"
        return "unknown"

    def cancel_task(self, task_id: str) -> dict[str, Any]:
        """Cancel pending work and reconcile anything already dispatched (T13)."""

        task = self.store.require_task(task_id)
        if task["status"] in {"COMPLETED", "FAILED", "CANCELLED"}:
            return {"cancelled": [], "stop_requested": []}
        cancelled = self.scheduler.cancel_pending(task_id)
        dispatched = [
            intent
            for intent in self.store.outbox_rows(["DISPATCHING", "DISPATCHED", "STOP_REQUESTED"])
            if intent["task_id"] == task_id
        ]
        if dispatched:
            self.store.set_task_status(task_id, "CANCELLING")
            for intent in dispatched:
                if intent["status"] == "DISPATCHING" or intent["status"] == "DISPATCHED":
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
        self.store.set_task_status(task_id, "CANCELLED")
        return {"cancelled": cancelled, "stop_requested": []}
