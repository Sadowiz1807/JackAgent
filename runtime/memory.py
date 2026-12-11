"""Durable memory: versioned, scoped, undoable (ARCHITECTURE §12).

Memory only becomes an argument source after being projected into
``task.facts`` with provenance (HARNESS §8.13).  Undo never rolls back an OS
side effect.
"""

from __future__ import annotations

import json
from typing import Any, Mapping

from runtime.errors import error
from runtime.store import next_id
from runtime.tasks import TaskStore

__all__ = ["MemoryService"]


class MemoryService:
    def __init__(self, store: TaskStore) -> None:
        self.store = store

    # ------------------------------------------------------------------
    def propose(
        self,
        *,
        kind: str,
        scope: Mapping[str, Any],
        key: str,
        value: Any,
        source_event_ids: list[str],
        memory_id: str | None = None,
    ) -> dict[str, Any]:
        for event_id in source_event_ids:
            if not self.store.log.exists(event_id):
                raise error("grounding_invalid", f"memory source event {event_id} does not exist")
        with self.store.db.transaction() as conn:
            if memory_id is None:
                memory_id = next_id(conn, "memory", prefix="mem_", width=3)
                row = conn.execute("SELECT MAX(version) AS v FROM memory WHERE memory_id = ?", (memory_id,)).fetchone()
                version = 1
            else:
                row = conn.execute("SELECT MAX(version) AS v FROM memory WHERE memory_id = ?", (memory_id,)).fetchone()
                version = int(row["v"] or 0) + 1
        memory = {
            "memory_id": memory_id,
            "version": version,
            "kind": kind,
            "status": "draft",
            "scope": dict(scope),
            "key": key,
            "value": value,
            "source_event_ids": source_event_ids,
            "supersedes": None,
            "undo_available": True,
        }
        self.store.commit(None, "memory_proposed", memory)
        self.store.commit(None, "memory_activated", {"memory_id": memory_id, "version": version})
        return self.get(memory_id, version)  # type: ignore[return-value]

    def activate(self, memory_id: str, version: int) -> None:
        memory = self.get(memory_id, version)
        if memory is None:
            raise error("schema_invalid", f"unknown memory {memory_id}@{version}")
        self.store.commit(None, "memory_activated", {"memory_id": memory_id, "version": int(version)})

    def revert(self, memory_id: str, version: int) -> None:
        memory = self.get(memory_id, version)
        if memory is None:
            raise error("schema_invalid", f"unknown memory {memory_id}@{version}")
        if not memory["undo_available"]:
            raise error("permission_denied", "memory version cannot be reverted")
        self.store.commit(None, "memory_reverted", {"memory_id": memory_id, "version": int(version)})

    def get(self, memory_id: str, version: int | None = None) -> dict[str, Any] | None:
        if version is None:
            row = self.store.db.conn.execute(
                "SELECT * FROM memory WHERE memory_id = ? ORDER BY version DESC LIMIT 1", (memory_id,)
            ).fetchone()
        else:
            row = self.store.db.conn.execute(
                "SELECT * FROM memory WHERE memory_id = ? AND version = ?", (memory_id, int(version))
            ).fetchone()
        if row is None:
            return None
        memory = dict(row)
        for key in ("scope",):
            memory[key] = json.loads(memory[key])
        memory["value"] = json.loads(memory["value"])
        memory["source_event_ids"] = json.loads(memory["source_event_ids"])
        memory["supersedes"] = json.loads(memory["supersedes"]) if memory["supersedes"] else None
        memory["undo_available"] = bool(memory["undo_available"])
        return memory

    def active(self, scope: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        rows = self.store.db.conn.execute(
            "SELECT memory_id, version FROM memory WHERE status = 'active' ORDER BY memory_id, version"
        ).fetchall()
        memories = [self.get(row["memory_id"], row["version"]) for row in rows]
        result = []
        for memory in memories:
            if memory is None:
                continue
            if scope is not None and not _scope_matches(memory["scope"], scope):
                continue
            result.append(memory)  # type: ignore[arg-type]
        return result

    # ------------------------------------------------------------------
    def facts_for_task(self, task: Mapping[str, Any]) -> list[dict[str, Any]]:
        facts: list[dict[str, Any]] = []
        existing = {fact["key"] for fact in task["facts"]}
        for memory in self.active({"user_id": "local_user"}):
            if memory["key"] in existing:
                continue
            facts.append(
                {
                    "key": memory["key"],
                    "value": memory["value"],
                    "source_ref": memory["memory_id"],
                    "source_revision": memory["version"],
                    "as_of": memory["created_at"],
                    "memory_provenance": {
                        "memory_id": memory["memory_id"],
                        "version": memory["version"],
                        "scope": memory["scope"],
                        "source_event_ids": memory["source_event_ids"],
                        "status": "active",
                        "checked_at": self.store.clock.now_iso(),
                    },
                }
            )
        return facts

    def verify_facts(self, facts: list[Mapping[str, Any]]) -> None:
        """Revalidate memory-backed facts before dispatch (HARNESS §8.13)."""

        for fact in facts:
            provenance = fact.get("memory_provenance")
            if not provenance:
                continue
            memory = self.get(provenance["memory_id"], int(provenance["version"]))
            if memory is None or memory["status"] != "active":
                raise error("stale_context", f"memory {provenance['memory_id']} is no longer active")


def _scope_matches(memory_scope: Mapping[str, Any], requested: Mapping[str, Any]) -> bool:
    for key, value in requested.items():
        if key in memory_scope and memory_scope[key] != value:
            return False
    return True
