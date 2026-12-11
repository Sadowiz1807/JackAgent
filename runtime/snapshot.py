"""Context builder and immutable snapshots (HARNESS.md §3.3, §8).

Snapshots are persisted before inference; ``snapshot_id`` hashes the canonical
input with the top-level ``snapshot_id`` removed.  Context pressure drops whole
structures (memory, old observations, optional capabilities/skills) and never
truncates JSON, schemas or acceptance criteria.
"""

from __future__ import annotations

import json
import math
from datetime import datetime
from typing import Any, Mapping

from contracts.serialize import serialize_prompt, snapshot_id
from runtime.clock import Clock
from runtime.errors import error
from runtime.memory import MemoryService
from runtime.registry import Registry
from runtime.tasks import TaskStore

__all__ = ["SnapshotBuilder", "latest_message_from_turn", "DEFAULT_POLICY"]


DEFAULT_POLICY: dict[str, Any] = {
    "external_search_enabled": True,
    "cross_task_context": "explicit_reference_only",
    "auto_complete_enabled": True,
    "confirmation_required_effects": ["destructive", "external"],
    "max_parallel_calls": 1,
    "skill_enforcement": "strict",
    "research_lang": "vi_then_en",
    "research_allow_domains": [],
    "research_block_domains": [],
}


def latest_message_from_turn(
    turn: Mapping[str, Any],
    *,
    reply_to: Mapping[str, Any] | None = None,
    explicit_target: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    suffix = str(turn["turn_id"]).replace("turn_", "")
    return {
        "id": f"msg_{suffix}",
        "turn_id": turn["turn_id"],
        "text_raw": turn["text_raw"],
        "text_normalized": turn["text_normalized"],
        "explicit_target": dict(explicit_target) if explicit_target else turn.get("explicit_target"),
        "reply_to": dict(reply_to) if reply_to else None,
        "asr": turn.get("asr"),
    }


class SnapshotBuilder:
    def __init__(
        self,
        store: TaskStore,
        registry: Registry,
        clock: Clock,
        config: Mapping[str, Any],
        *,
        memory: MemoryService | None = None,
    ) -> None:
        self.store = store
        self.registry = registry
        self.clock = clock
        self.config = config
        self.memory = memory

    # ------------------------------------------------------------------
    def build(
        self,
        task_id: str,
        trigger: Mapping[str, Any],
        *,
        request_id: str,
        latest_message: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        task = self.store.require_task(task_id)
        facts = list(task["facts"])
        if self.memory is not None:
            facts.extend(self.memory.facts_for_task(task))
        task_view = {
            "task_id": task["task_id"],
            "label": task["label"],
            "goal": task["goal"],
            "status": task["status"],
            "revision": task["revision"],
            "acceptance_criteria": task["acceptance_criteria"],
            "facts": facts,
            "open_questions": [
                {
                    "question_id": question["question_id"],
                    "kind": question["kind"],
                    "purpose": question["purpose"],
                    "version": question["version"],
                    "status": question["status"],
                }
                for question in self.store.open_questions(task_id)
            ],
            "steps": [
                {
                    "step_id": step["step_id"],
                    "status": step["status"],
                    "capability": step["capability"],
                    "depends_on": step["depends_on"],
                    "result_ref": step["result_ref"],
                }
                for step in self.store.steps_for_task(task_id)
            ],
            "pending_calls": [
                {"call_id": call["call_id"], "capability": call["capability"], "status": call["status"]}
                for call in self.store.pending_calls(task_id)
            ],
        }
        if task.get("derived_from_task_id"):
            task_view["derived_from_task_id"] = task["derived_from_task_id"]

        observations = [
            self._observation_view(observation)
            for observation in self.store.observations_for_task(task_id)
        ]
        query = f"{task['label']} {task['goal']}"
        skills = self.registry.project_skills(query, top_k=int(self.config.get("skills_top_k", 5)))
        capabilities = self.registry.public_capabilities()
        retrieved_memory = (
            [
                {
                    "memory_id": memory["memory_id"],
                    "version": memory["version"],
                    "kind": memory["kind"],
                    "scope": memory["scope"],
                    "key": memory["key"],
                    "value": memory["value"],
                    "source_event_ids": memory["source_event_ids"],
                    "undo_available": memory["undo_available"],
                }
                for memory in self.memory.active({"user_id": "local_user"})[:8]
            ]
            if self.memory is not None
            else []
        )
        recent_steps = []
        for event in self.store.log.last_for_task(task_id, 8):
            recent_steps.append(
                {
                    "event_id": event["event_id"],
                    "step_id": event["payload"].get("step_id"),
                    "type": event["type"],
                }
            )

        limit = int(self.config.get("context_limit_tokens", 6144))
        summary = {
            "schema_version": "root-step/2.0",
            "request_id": request_id,
            "task_id": task_id,
            "task_revision": task["revision"],
            "snapshot_id": "snap_000000000000",
            "trigger": {
                "type": trigger["type"],
                "event_id": trigger["event_id"],
                "turn_id": trigger.get("turn_id"),
                "payload": trigger.get("payload", {}),
            },
            "task": task_view,
            "latest_message": dict(latest_message) if latest_message else None,
            "observations": observations,
            "skills": skills,
            "capabilities": capabilities,
            "retrieved_memory": retrieved_memory,
            "recent_steps": recent_steps,
            "budget": self._budget(task, limit, 0),
            "policy": self._policy(),
        }
        summary = self._fit(summary, limit)
        final_id = snapshot_id(summary)
        summary["snapshot_id"] = final_id
        summary["budget"] = self._budget(task, limit, self._estimate(serialize_prompt(summary)))
        # Re-hash after the budget projection changes the payload.
        final_id = snapshot_id(summary)
        summary["snapshot_id"] = final_id
        self.store.persist_snapshot(summary)
        return summary

    # ------------------------------------------------------------------
    def _observation_view(self, observation: Mapping[str, Any]) -> dict[str, Any]:
        view = {
            "id": observation["id"],
            "source": observation["source"],
            "source_event_ids": observation["source_event_ids"],
            "observed_at": observation["observed_at"],
            "revision": observation["revision"],
            "trust": observation["trust"],
            "data": observation["data"],
        }
        if observation.get("resource"):
            view["resource"] = observation["resource"]
        if observation.get("derived_from"):
            view["derived_from"] = observation["derived_from"]
        if observation.get("verification"):
            view["verification"] = observation["verification"]
        return view

    def _budget(self, task: Mapping[str, Any], limit: int, used_tokens: int) -> dict[str, int]:
        budget = task["budget"]
        return {
            "model_steps_remaining": int(budget["model_steps_remaining"]),
            "tool_calls_remaining": int(budget["tool_calls_remaining"]),
            "context_tokens_remaining": max(0, limit - used_tokens),
        }

    def _policy(self) -> dict[str, Any]:
        policy = dict(DEFAULT_POLICY)
        policy.update(self.config.get("policy", {}))
        return policy

    @staticmethod
    def _estimate(text: str) -> int:
        # Conservative Vietnamese/JSON estimate: ~2.5 characters per token.
        return int(math.ceil(len(text) / 2.5))

    def _fit(self, snapshot: dict[str, Any], limit: int) -> dict[str, Any]:
        while self._estimate(serialize_prompt(snapshot)) > limit:
            if snapshot["retrieved_memory"]:
                snapshot["retrieved_memory"].pop(0)
            elif snapshot["observations"]:
                snapshot["observations"].pop(0)
            elif snapshot["capabilities"]:
                snapshot["capabilities"].pop()
            elif snapshot["skills"]:
                snapshot["skills"].pop()
            else:
                raise error("context_overflow", "snapshot exceeds context limit even after structural trimming")
        return snapshot

    # ------------------------------------------------------------------
    def persist_request(self, request: Mapping[str, Any]) -> None:
        self.store.persist_request(request)

    def request_metadata(self, request_id: str, snapshot: Mapping[str, Any]) -> dict[str, Any]:
        model = self.config.get("model", {})
        return {
            "request_id": request_id,
            "task_id": snapshot["task_id"],
            "snapshot_id": snapshot["snapshot_id"],
            "model_version": model.get("model_version", "fake-root/0.0.0"),
            "registry_version": self.registry.version,
            "created_at": self.clock.now_iso(),
        }
