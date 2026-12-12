"""Outbox, leases and executor dispatch (HARNESS.md §15, §18).

The dispatch intent is persisted before the executor is called; a crash before
``call_dispatched`` leaves the intent ``DISPATCHING`` and recovery classifies it
as UNKNOWN.  Locks are taken in sorted resource-key order to avoid deadlocks.
"""

from __future__ import annotations

import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from contextlib import contextmanager
from datetime import timedelta
from typing import Any, Callable, Iterator, Mapping, Sequence

from jsonschema import Draft202012Validator

from runtime.clock import Clock, to_iso
from runtime.errors import HarnessError, error
from runtime.registry import Registry
from runtime.resources import ResourceContext
from runtime.authorization import authorize_call
from runtime.store import next_id
from runtime.tasks import TaskStore

__all__ = ["Scheduler", "LockManager"]


class LockManager:
    def __init__(self) -> None:
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock(self, key: str) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            return lock

    @contextmanager
    def acquire(self, keys: Sequence[str]) -> Iterator[None]:
        ordered = sorted(set(keys))
        locks = [self._lock(key) for key in ordered]
        for lock in locks:
            lock.acquire()
        try:
            yield
        finally:
            for lock in reversed(locks):
                lock.release()


class Scheduler:
    def __init__(
        self,
        store: TaskStore,
        registry: Registry,
        clock: Clock,
        config: Mapping[str, Any],
        *,
        project_root: Any = ".",
    ) -> None:
        self.store = store
        self.registry = registry
        self.clock = clock
        self.config = config
        self.project_root = project_root
        self.locks = LockManager()
        self.lease_ttl_s = int(config.get("scheduler", {}).get("lease_ttl_s", 30))
        self.owner = f"{uuid.uuid4().hex[:8]}"
        self._pool = ThreadPoolExecutor(max_workers=int(config.get("executor_workers", 4)))
        self._pre_dispatch_hook: Callable[[Mapping[str, Any]], None] | None = None

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    # ------------------------------------------------------------------
    def pending(self) -> list[dict[str, Any]]:
        return self.store.outbox_rows(["QUEUED"])

    def dispatch_pending(
        self,
        *,
        parallel: bool = True,
        on_result: Callable[[str, Mapping[str, Any]], None] | None = None,
    ) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
        rows = self.pending()
        if not rows:
            return []
        if not parallel:
            results = [(row, self.dispatch_one(row)) for row in rows]
        else:
            collected: dict[str, dict[str, Any] | None] = {}
            workers = int(self.config.get("scheduler", {}).get("max_parallel_calls", self.config.get("max_parallel_calls", 1)))

            def run(row: dict[str, Any]) -> None:
                collected[row["call_id"]] = self.dispatch_one(row)

            with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="sched") as pool:
                futures = [pool.submit(run, row) for row in rows]
                for future in futures:
                    future.result()
            results = [(row, collected.get(row["call_id"])) for row in rows]
        if on_result is not None:
            for row, result in results:
                on_result(row["task_id"], {"row": row, "result": result})
        return results

    # ------------------------------------------------------------------
    def dispatch_one(self, intent: Mapping[str, Any]) -> dict[str, Any] | None:
        current_intent = self.store.get_outbox(intent["call_id"])
        if current_intent is None or current_intent["status"] != "QUEUED":
            return None
        dependencies = current_intent.get("meta", {}).get("depends_on", [])
        for step_id in dependencies:
            row = self.store.db.conn.execute("SELECT status FROM steps WHERE step_id = ?", (step_id,)).fetchone()
            if row is None or row["status"] in {"FAILED", "SKIPPED", "CANCELLED", "STOPPED"}:
                self._reject(current_intent, "skipped", f"prerequisite {step_id} did not succeed")
                return None
            if row["status"] != "SUCCEEDED":
                return None
        task = self.store.get_task(intent["task_id"])
        if task is None or task["status"] in {"COMPLETED", "FAILED", "CANCELLED", "CANCELLING"}:
            self._reject(intent, "cancelled", "task is not dispatchable")
            return None
        with self.locks.acquire(intent["resource_keys"]):
            task = self.store.require_task(intent["task_id"])
            reason = self._revalidate(intent, task)
            if reason is not None:
                code, status = reason
                self._reject(intent, status, code)
                return {"status": status, "error": code}
            if not self._mark_dispatching(intent):
                return None
            if self._pre_dispatch_hook is not None:
                self._pre_dispatch_hook(intent)
            result = self._invoke(intent)
            if result.get("status") == "unknown":
                self._block_resources(intent, str(result.get("error", "unknown_side_effect")))
                self._commit_unknown(intent, result.get("error", "transport"))
                return result
            self._commit_dispatched(intent)
            return self._commit_result(intent, result)

    # ------------------------------------------------------------------
    def _revalidate(self, intent: Mapping[str, Any], task: Mapping[str, Any]) -> tuple[str, str] | None:
        meta = intent.get("meta", {})
        blocked = self._blocked_resources(intent.get("resource_keys") or [])
        if blocked:
            return "unknown_side_effect", "skipped"
        if meta.get("registry_version") and meta["registry_version"] != self.registry.version:
            return "registry_version_mismatch", "skipped"
        try:
            capability = self.registry.capability(intent["capability"], intent["capability_version"])
        except HarnessError:
            return "resource_not_allowed", "skipped"
        proposal_id = meta.get("proposal_id")
        confirmed = False
        if proposal_id:
            row = self.store.db.conn.execute(
                "SELECT status FROM proposals WHERE proposal_id = ?", (proposal_id,)
            ).fetchone()
            confirmed = row is not None and row["status"] == "consumed"
            if not confirmed:
                return "permission_denied", "skipped"
        try:
            authorize_call(
                {"name": intent["capability"], "version": intent["capability_version"], "arguments": intent["arguments"]},
                registry=self.registry,
                policy=self.config["policy"],
                skill_id=intent.get("skill_id"),
                mode=str(self.config.get("resources", {}).get("mode", "real")),
                confirmed=confirmed,
                task_status=task["status"],
                granted_scopes=self.config.get("security", {}).get("granted_permission_scopes"),
            )
        except HarnessError as exc:
            return exc.code, "skipped"
        for resource_id, revision in (meta.get("resource_revisions") or {}).items():
            if self.store.resource_revision(resource_id) != int(revision):
                return "stale_context", "skipped"
        for source in (meta.get("argument_sources") or {}).values():
            if source.get("kind") == "fact":
                fact = next((item for item in task["facts"] if item["key"] == source["ref"]), None)
                if fact is None or not fact.get("memory_provenance"):
                    continue
                provenance = fact["memory_provenance"]
                memory = self.store.db.conn.execute(
                    "SELECT status FROM memory WHERE memory_id = ? AND version = ?",
                    (provenance["memory_id"], provenance["version"]),
                ).fetchone()
                if memory is None or memory["status"] != "active":
                    return "stale_context", "skipped"
        for _ref, provenance in (meta.get("fact_provenance") or {}).items():
            memory = self.store.db.conn.execute(
                "SELECT status FROM memory WHERE memory_id = ? AND version = ?",
                (provenance["memory_id"], provenance["version"]),
            ).fetchone()
            if memory is None or memory["status"] != "active":
                return "stale_context", "skipped"
        if capability["execution"]["effect"] in ("destructive", "external"):
            proposal_id = meta.get("proposal_id")
            if proposal_id:
                row = self.store.db.conn.execute(
                    "SELECT status FROM proposals WHERE proposal_id = ?", (proposal_id,)
                ).fetchone()
                if row is None or row["status"] != "consumed":
                    return "permission_denied", "skipped"
            else:
                return "permission_denied", "skipped"
        return None

    def _invoke(self, intent: Mapping[str, Any]) -> dict[str, Any]:
        capability = self.registry.capability(intent["capability"], intent["capability_version"])
        function = self.registry.resources.executor(intent["capability"])
        context = ResourceContext(
            project_root=self.registry.resources.project_root,
            data_dir=self.registry.resources.data_dir,
            config={
                **dict(self.config),
                "mode": self.config.get("resources", {}).get("mode", self.config.get("resource_mode", "real")),
                "idempotency_key": intent["idempotency_key"],
                "resource_revision": self.store.resource_revision(
                    self.registry.resources.resource_for_capability(intent["capability"]).resource_id
                ),
            },
        )
        timeout_s = max(0.001, capability["execution"]["timeout_ms"] / 1000)
        future = self._pool.submit(function, intent["arguments"], context)
        try:
            result = future.result(timeout=timeout_s)
        except FutureTimeout:
            future.cancel()
            return {"status": "unknown", "error": "tool_timeout"}
        except Exception as exc:  # executor crash: side effect may have happened
            return {"status": "unknown", "error": f"tool_failed:{type(exc).__name__}"}
        if not isinstance(result, dict) or "status" not in result:
            return {"status": "failed", "error": "tool_failed:invalid executor result", "data": {}}
        if result["status"] == "succeeded":
            errors = sorted(Draft202012Validator(capability["output_schema"]).iter_errors(result.get("data", {})))
            if errors:
                return {"status": "failed", "error": f"tool_failed:output_schema:{errors[0].message}", "data": {}}
            if capability["execution"]["effect"] != "read" and not result.get("verification"):
                return {"status": "failed", "error": "tool_failed:missing verification", "data": result.get("data", {})}
        return result

    # ------------------------------------------------------------------
    def _mark_dispatching(self, intent: Mapping[str, Any]) -> bool:
        lease_until = to_iso(self.clock.now() + timedelta(seconds=self.lease_ttl_s))
        with self.store.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE outbox SET status = 'DISPATCHING', lease_owner = ?, lease_until = ?, updated_at = ? "
                "WHERE call_id = ? AND status = 'QUEUED' AND (lease_owner IS NULL OR lease_owner = ?)",
                (self.owner, lease_until, self.clock.now_iso(), intent["call_id"], self.owner),
            )
            if cursor.rowcount != 1:
                return False
            step = conn.execute(
                "UPDATE steps SET status = 'DISPATCHING' WHERE step_id = ? AND status = 'QUEUED'",
                (intent["step_id"],),
            )
            if step.rowcount != 1:
                raise error("stale_context", "step is no longer dispatchable")
            return True

    def _block_resources(self, intent: Mapping[str, Any], reason: str) -> None:
        with self.store.db.transaction() as conn:
            for key in intent.get("resource_keys") or []:
                conn.execute(
                    "INSERT INTO resource_blocks(resource_key, call_id, reason, created_at) VALUES(?, ?, ?, ?) "
                    "ON CONFLICT(resource_key) DO UPDATE SET call_id = excluded.call_id, reason = excluded.reason, created_at = excluded.created_at",
                    (key, intent["call_id"], reason, self.clock.now_iso()),
                )

    def clear_resource_blocks(self, call_id: str) -> None:
        with self.store.db.transaction() as conn:
            conn.execute("DELETE FROM resource_blocks WHERE call_id = ?", (call_id,))

    def _blocked_resources(self, keys: Sequence[str]) -> list[str]:
        if not keys:
            return []
        marks = ",".join("?" for _ in keys)
        rows = self.store.db.conn.execute(
            f"SELECT resource_key FROM resource_blocks WHERE resource_key IN ({marks})", tuple(keys)
        ).fetchall()
        return [row["resource_key"] for row in rows]

    def _commit_dispatched(self, intent: Mapping[str, Any]) -> None:
        self.store.commit(
            intent["task_id"],
            "call_dispatched",
            {"call_id": intent["call_id"], "step_id": intent["step_id"], "owner": self.owner},
        )

    def _commit_unknown(self, intent: Mapping[str, Any], reason: str) -> None:
        self.store.commit(
            intent["task_id"],
            "call_unknown",
            {"call_id": intent["call_id"], "step_id": intent["step_id"], "error": reason},
        )

    def _commit_result(self, intent: Mapping[str, Any], result: Mapping[str, Any]) -> dict[str, Any]:
        capability = self.registry.capability(intent["capability"], intent["capability_version"])
        effect = capability["execution"]["effect"]
        resource = self.registry.resources.resource_for_capability(intent["capability"])
        if result["status"] == "succeeded" and effect != "read":
            revision = self.store.bump_resource_revision(resource.resource_id)
        else:
            revision = self.store.resource_revision(resource.resource_id)
        observation_id = f"obs_{intent['call_id']}"
        payload = {
            "call_id": intent["call_id"],
            "step_id": intent["step_id"],
            "status": result["status"],
            "data": result.get("data", {}),
            "verification": result.get("verification"),
            "error": result.get("error"),
            "observation_id": observation_id,
        }
        call_event = self.store.commit(intent["task_id"], "call_result", payload)
        observation = {
            "id": observation_id,
            "source": intent["capability"],
            "source_event_ids": [call_event["event_id"]],
            "observed_at": self.clock.now_iso(),
            "revision": self.store.require_task(intent["task_id"])["revision"],
            "trust": "web" if self.registry.resources.is_web(intent["capability"]) else (
                "tool_output" if effect != "read" else "local_state"
            ),
            "resource": {
                "key": (intent.get("resource_keys") or [resource.resource_id])[0],
                "revision": revision,
            },
            "data": result.get("data", {}),
        }
        if result.get("verification"):
            observation["verification"] = result["verification"]
        self.store.commit(intent["task_id"], "observation_recorded", observation)
        self._maybe_retry(intent, result)
        return result

    def _maybe_retry(self, intent: Mapping[str, Any], result: Mapping[str, Any]) -> None:
        if result.get("status") != "failed" or not result.get("retryable"):
            return
        if intent["retry_policy"] != "safe_retry" or intent["attempt"] >= intent["max_attempts"]:
            return
        # Transport-level safe retry keeps the same logical step and key.
        with self.store.db.transaction() as conn:
            conn.execute(
                "UPDATE outbox SET status = 'QUEUED', attempt = attempt + 1, updated_at = ? WHERE call_id = ? AND status = 'FAILED'",
                (self.clock.now_iso(), intent["call_id"]),
            )

    def _reject(self, intent: Mapping[str, Any], status: str, reason: str) -> None:
        self.store.commit(
            intent["task_id"],
            "call_result",
            {
                "call_id": intent["call_id"],
                "step_id": intent["step_id"],
                "status": status,
                "data": {},
                "verification": None,
                "error": reason,
                "observation_id": None,
            },
        )

    # ------------------------------------------------------------------
    def cancel_pending(self, task_id: str) -> list[str]:
        """Cancel work that has not been dispatched (T13)."""

        cancelled = []
        for intent in self.store.outbox_rows(["QUEUED"]):
            if intent["task_id"] != task_id:
                continue
            self._reject(intent, "cancelled", "cancelled before dispatch")
            cancelled.append(intent["call_id"])
        return cancelled
