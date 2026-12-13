"""Context builder and immutable snapshots (HARNESS.md §3.3, §8).

Snapshots are persisted before inference; ``snapshot_id`` hashes the canonical
input with the top-level ``snapshot_id`` removed.  Context pressure drops whole
structures (memory, old observations, optional capabilities/skills) and never
truncates JSON, schemas or acceptance criteria.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Iterable, Mapping

from contracts.serialize import serialize_prompt, snapshot_id
from contracts.text import normalize_text
from runtime.clock import Clock
from runtime.errors import error
from runtime.memory import MemoryService
from runtime.registry import Registry
from runtime.tasks import TaskStore
from runtime.verifiers import public_criterion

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
    segment_quote: str | None = None,
    segment_id: str | None = None,
) -> dict[str, Any]:
    """Build the public message view.

    When a segment is routed, the message text is the segment's raw quote — the
    full turn stays in the journal for provenance but a task only sees its own
    segment (H06).  ``segment_id`` is appended to the message id so derived
    observations from different segments cannot collide.
    """

    suffix = str(turn["turn_id"]).replace("turn_", "")
    if segment_quote is not None:
        text_raw = segment_quote
        text_normalized = normalize_text(segment_quote)
        suffix = f"{suffix}_{str(segment_id or 'seg').split(':')[-1]}"
    else:
        text_raw = turn["text_raw"]
        text_normalized = turn["text_normalized"]
    return {
        "id": f"msg_{suffix}",
        "turn_id": turn["turn_id"],
        "text_raw": text_raw,
        "text_normalized": text_normalized,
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
        token_counter: Callable[[str], int] | None = None,
        capability_embedding: Callable[[str], list[float]] | None = None,
    ) -> None:
        self.store = store
        self.registry = registry
        self.clock = clock
        self.config = config
        self.memory = memory
        self.token_counter = token_counter or self._estimate
        self.capability_embedding = capability_embedding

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
            "acceptance_criteria": [public_criterion(item) for item in task["acceptance_criteria"]],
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
        if latest_message:
            query = f"{query} {latest_message.get('text_normalized') or latest_message.get('text_raw') or ''}"
        skills = self.registry.project_skills(query, top_k=int(self.config.get("skills_top_k", 5)))
        required_capabilities = []
        for skill in skills:
            for name in skill.get("allowed_capabilities", []):
                if name not in required_capabilities:
                    required_capabilities.append(name)
        capabilities = self.registry.project_capabilities(
            query,
            top_k=int(self.config.get("capabilities_top_k", 12)),
            required=required_capabilities,
            embedding=self.capability_embedding,
        )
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

        model_config = self.config.get("model", {})
        limit = int(model_config.get("context_limit_tokens", self.config.get("context_limit_tokens", 6144)))
        output_reserve = int(model_config.get("max_new_tokens", 512))
        template = str(model_config.get("prompt_template", ""))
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
            "budget": self._budget(task, limit, 0, output_reserve),
            "policy": self._policy(),
        }
        if any(skill.get('flow_variants') for skill in skills):
            summary['schema_version'] = 'root-step/2.1'
        summary = self._fit(summary, limit, output_reserve, template,
                            protected_capabilities=required_capabilities)
        final_id = snapshot_id(summary)
        summary["snapshot_id"] = final_id
        usage = self._usage(summary, template)
        summary["budget"] = self._budget(task, limit, usage, output_reserve)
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

    def _budget(self, task: Mapping[str, Any], limit: int, used_tokens: int, output_reserve: int) -> dict[str, int]:
        budget = task["budget"]
        return {
            "model_steps_remaining": int(budget["model_steps_remaining"]),
            "tool_calls_remaining": int(budget["tool_calls_remaining"]),
            "context_tokens_remaining": max(0, limit - used_tokens - output_reserve),
        }

    def _policy(self) -> dict[str, Any]:
        policy = dict(DEFAULT_POLICY)
        policy.update(self.config.get("policy", {}))
        return policy

    @staticmethod
    def _estimate(text: str) -> int:
        # Conservative Vietnamese/JSON estimate used only when no tokenizer is
        # injected.  Production must inject the artifact tokenizer.
        return int(math.ceil(len(text) / 2.5))

    def _usage(self, snapshot: Mapping[str, Any], template: str = "") -> int:
        return int(self.token_counter(template + serialize_prompt(snapshot)))

    def _protected_observations(self, snapshot: Mapping[str, Any]) -> set[str]:
        protected: set[str] = set()
        for fact in snapshot["task"]["facts"]:
            protected.add(str(fact.get("source_ref")))
        for step in snapshot["task"]["steps"]:
            if step.get("result_ref"):
                protected.add(str(step["result_ref"]))
        return protected

    def _fit(self, snapshot: dict[str, Any], limit: int, output_reserve: int, template: str,
             *, protected_capabilities: Iterable[str] = ()) -> dict[str, Any]:
        protected = self._protected_observations(snapshot)
        protected_caps = set(protected_capabilities)
        while self._usage(snapshot, template) + output_reserve > limit:
            if snapshot["retrieved_memory"]:
                snapshot["retrieved_memory"].pop(0)
                continue
            removable = [
                index
                for index, observation in enumerate(snapshot["observations"])
                if observation["id"] not in protected
            ]
            if removable:
                snapshot["observations"].pop(removable[0])
                continue
            if snapshot["skills"]:
                snapshot["skills"].pop()
                continue
            if snapshot["capabilities"]:
                removable = [index for index, capability in enumerate(snapshot["capabilities"])
                             if capability["name"] not in protected_caps]
                if removable:
                    snapshot["capabilities"].pop(removable[0])
                    continue
            raise error(
                "context_overflow",
                "snapshot exceeds context limit and only evidence-protected observations remain",
            )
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
