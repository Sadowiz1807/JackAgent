"""Harness orchestration (HARNESS.md §2, §9, §11, §15, §17).

The model proposes; this class is the only component that commits state, grants
permissions, dispatches tools and declares completion.  Inference never holds
a transaction or a resource lock.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Protocol, Sequence

from contracts.serialize import arguments_hash, serialize_prompt
from runtime.clock import Clock
from runtime.errors import HarnessError, error
from runtime.memory import MemoryService
from runtime.permissions import PermissionGate
from runtime.questions import QuestionService
from runtime.recovery import Recovery
from runtime.registry import Registry
from runtime.responses import ResponseService, TTSItem, TTSQueue
from runtime.router import Router, infer_explicit_target
from runtime.scheduler import Scheduler
from runtime.snapshot import SnapshotBuilder, latest_message_from_turn
from runtime.store import next_id
from runtime.tasks import EventSpec, TaskStore, TERMINAL_STATUSES
from runtime.validate import validate_input, validate_output, validate_finish_evidence
from runtime.verifiers import VerifierRegistry
from runtime.authorization import authorize_call
from contracts.text import normalize_text

__all__ = ["Harness", "Predictor", "AdvanceResult"]


class Predictor(Protocol):
    def predict(self, prompt: str) -> dict[str, Any] | str:  # pragma: no cover - protocol
        ...


@dataclass
class AdvanceResult:
    status: str
    task_id: str
    decision_type: str | None = None
    error_code: str | None = None
    message: str | None = None
    request_id: str | None = None
    snapshot_id: str | None = None


class Harness:
    def __init__(
        self,
        *,
        store: TaskStore,
        registry: Registry,
        clock: Clock,
        config: Mapping[str, Any],
        predictor: Predictor | Callable[[str], Any],
        project_root: str = ".",
        enforce_bootstrap: bool = True,
        token_counter: Callable[[str], int] | None = None,
    ) -> None:
        self.store = store
        self.registry = registry
        self.clock = clock
        self.config = dict(config)
        self.predictor = predictor
        self.project_root = project_root
        if enforce_bootstrap:
            self.registry.skills.bootstrap_ok()

        self.router = Router(store)
        self.questions = QuestionService(store)
        self.permissions = PermissionGate(
            store.db,
            clock,
            ttl_s=int(self.config.get("scheduler", {}).get("confirmation_ttl_s", 600)),
        )
        self.memory = MemoryService(store)
        self.responses = ResponseService(store, clock)
        self.snapshot_builder = SnapshotBuilder(
            store, registry, clock, self.config, memory=self.memory, token_counter=token_counter,
        )
        self.verifiers = VerifierRegistry()
        self.scheduler = Scheduler(store, registry, clock, self.config, project_root=project_root)
        self.recovery = Recovery(store, registry, clock, self.scheduler, config=dict(self.config))
        if self.config.get("recovery", {}).get("expire_confirmations_on_start", True):
            self.recovery.expire_pending_confirmations()
        self.tts = TTSQueue()
        self._root_lock = threading.RLock()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @property
    def policy(self) -> dict[str, Any]:
        return self.snapshot_builder._policy()

    def _resource_mode(self) -> str:
        return str(self.config.get("resources", {}).get("mode", "real"))

    def _granted_scopes(self) -> list[str] | None:
        scopes = self.config.get("security", {}).get("granted_permission_scopes")
        return list(scopes) if scopes is not None else None

    def _budget(self) -> dict[str, Any]:
        budget = self.config["budget"]
        return {
            "model_steps_limit": int(budget["model_steps"]),
            "tool_calls_limit": int(budget["tool_calls"]),
            "model_steps_remaining": int(budget["model_steps"]),
            "tool_calls_remaining": int(budget["tool_calls"]),
            "research": {
                "search_remaining": int(budget["research_search"]),
                "fetch_remaining": int(budget["research_fetch"]),
                "bytes_remaining": int(budget["research_bytes"]),
            },
        }

    def _predict(self, prompt: str) -> dict[str, Any]:
        predictor = self.predictor
        try:
            raw = predictor.predict(prompt) if hasattr(predictor, "predict") else predictor(prompt)  # type: ignore[operator]
        except json.JSONDecodeError as exc:
            raise error("schema_invalid", f"model output is not JSON: {exc.msg}") from exc
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise error("schema_invalid", f"model output is not JSON: {exc.msg}") from exc
        if not isinstance(raw, dict):
            raise error("schema_invalid", "model output must be a JSON object")
        return raw

    def _meta_get(self, key: str, default: str = "") -> str:
        row = self.store.db.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def _meta_set(self, key: str, value: str) -> None:
        with self.store.db.transaction() as conn:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def _next_step_id(self, task_id: str) -> str:
        with self.store.db.transaction() as conn:
            suffix = next_id(conn, f"step.{task_id}", prefix="", width=2)
        return f"{task_id}:step_{suffix}"

    # ------------------------------------------------------------------
    # Derived observations (parameter normalizer; HARNESS C17)
    # ------------------------------------------------------------------
    def _record_derived_observations(
        self,
        task_id: str,
        message: Mapping[str, Any],
        source_event_id: str,
    ) -> None:
        from runtime.resolve import extract_quantities

        observation_id = f"obs_derived_{str(message['id']).replace('msg_', '')}"
        if self.store.get_observation(observation_id) is not None:
            return
        quantities = extract_quantities(message["text_raw"])
        if not quantities:
            return
        task = self.store.require_task(task_id)
        for index, quantity in enumerate(quantities):
            each_id = observation_id if index == 0 else f"{observation_id}_{index + 1}"
            self.store.commit(
                task_id,
                "observation_recorded",
                {
                    "id": each_id,
                    "source": "parameter_normalizer",
                    "source_event_ids": [source_event_id],
                    "observed_at": self.clock.now_iso(),
                    "revision": task["revision"],
                    "trust": "derived",
                    "derived_from": [message["id"]],
                    "data": {
                        "surface": quantity["surface"],
                        "value": quantity["value"],
                        "unit": quantity["unit"],
                    },
                },
                causation_id=source_event_id,
            )

    # ------------------------------------------------------------------
    # Task creation
    # ------------------------------------------------------------------
    def create_task(
        self,
        *,
        label: str,
        goal: str,
        criteria: Sequence[Mapping[str, Any]],
        turn_id: str | None = None,
        derived_from_task_id: str | None = None,
        status: str = "READY",
    ) -> dict[str, Any]:
        return self.store.create_task(
            label=label,
            goal=goal,
            acceptance_criteria=list(criteria),
            budget=self._budget(),
            created_by_turn_id=turn_id,
            derived_from_task_id=derived_from_task_id,
            turn_id=turn_id,
            status=status,
        )

    def _default_task_spec(self, text: str, turn_id: str) -> dict[str, Any]:
        with self.store.db.transaction() as conn:
            task_id = next_id(conn, "task", prefix="task_")
        number = int(task_id.split("_")[1])
        short = " ".join(text.strip().split())[:60]
        return {
            "task_id": task_id,
            "label": f"Tác vụ {number} — {short}",
            "goal": text.strip(),
            "criteria": [
                {
                    "criterion_id": "c1",
                    "text": "Yêu cầu của người dùng được thực hiện và xác minh.",
                    "required": True,
                    "kind": "action_state",
                    "verification": "readback",
                }
            ],
        }

    def _create_task_from_spec(self, spec: Mapping[str, Any], turn_id: str) -> dict[str, Any]:
        return self.store.create_task(
            label=spec["label"],
            goal=spec["goal"],
            acceptance_criteria=list(spec["criteria"]),
            budget=self._budget(),
            created_by_turn_id=turn_id,
            derived_from_task_id=spec.get("derived_from_task_id"),
            turn_id=turn_id,
            task_id=spec.get("task_id"),
        )

    # ------------------------------------------------------------------
    # Turns
    # ------------------------------------------------------------------
    def submit_turn(
        self,
        text_raw: str,
        *,
        explicit_target: Mapping[str, Any] | None = None,
        route_decisions: Sequence[Mapping[str, Any]] | Mapping[str, Any] | None = None,
        segments: Sequence[Mapping[str, Any]] | None = None,
        asr: Mapping[str, Any] | None = None,
        task_spec: Mapping[str, Any] | None = None,
        auto_run: bool = True,
    ) -> list[dict[str, Any]]:
        turn = self.router.create_turn(text_raw, explicit_target=dict(explicit_target) if explicit_target else None, asr=dict(asr) if asr else None)
        try:
            segment_record = self.router.build_segments(turn, requested=segments)
        except HarnessError:
            question = self.questions.ask_routing(
                turn_id=turn["turn_id"],
                segment_id=f"{turn['turn_id']}:seg_01",
                text="Bạn muốn áp dụng yêu cầu này cho phần nào?",
                candidate_task_ids=[task["task_id"] for task in self.store.list_tasks()],
            )
            return [{"status": "clarify_route", "turn_id": turn["turn_id"], "question": question}]

        if route_decisions is None:
            decisions: list[Mapping[str, Any] | None] = [None] * len(segment_record["segments"])
        elif isinstance(route_decisions, Mapping):
            decisions = [route_decisions]
        else:
            decisions = list(route_decisions)

        results: list[dict[str, Any]] = []
        for index, segment in enumerate(segment_record["segments"]):
            decision = decisions[index] if index < len(decisions) else None
            result = self._handle_segment(turn, segment, decision, task_spec=task_spec)
            results.append(result)
            if auto_run and result.get("status") in {"advanced", "calls_queued", "reply", "task_created"}:
                self.pump()
        return results

    def _handle_segment(
        self,
        turn: Mapping[str, Any],
        segment: Mapping[str, Any],
        decision: Mapping[str, Any] | None,
        *,
        task_spec: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        tasks = self.store.list_tasks()
        if decision is None:
            decision = self._infer_route(turn, segment, tasks)
        decision = dict(decision)
        decision.setdefault("turn_id", turn["turn_id"])
        decision.setdefault("segment_id", segment["segment_id"])
        validated = self.router.decide(turn, segment, decision, tasks=tasks)
        route_type = validated["route_type"]
        segment_quote = str(segment["source"]["quote"])
        segment_id = str(segment["segment_id"])
        trigger_payload = {"segment_id": segment_id}

        if route_type == "clarify_route":
            event = self.router.commit_route(turn["turn_id"], validated, task_id=None)
            text = self._clarify_text(validated)
            question = self.questions.ask_routing(
                turn_id=turn["turn_id"],
                segment_id=segment_id,
                text=text,
                candidate_task_ids=validated["candidate_task_ids"],
            )
            self.tts.enqueue_question(TTSItem("question", question["text"], question_id=question["question_id"]))
            return {"status": "clarify_route", "question": question, "event_id": event["event_id"]}

        if route_type == "new_task":
            event = self.router.commit_route(turn["turn_id"], validated, task_id=None)
            spec = dict(task_spec) if task_spec else self._default_task_spec(segment_quote, turn["turn_id"])
            spec.setdefault("task_id", None)
            task = self._create_task_from_spec(spec, turn["turn_id"])
            latest = latest_message_from_turn(turn, segment_quote=segment_quote, segment_id=segment_id)
            advance = self.advance(
                task["task_id"],
                {"type": "user_request", "event_id": event["event_id"], "turn_id": turn["turn_id"], "payload": trigger_payload},
                latest_message=latest,
            )
            return {"status": "task_created", "task": self.store.require_task(task["task_id"]), "advance": advance}

        task_id = validated["target_task_id"]
        if route_type == "cancel":
            event = self.router.commit_route(turn["turn_id"], validated, task_id=task_id)
            outcome = self.recovery.cancel_task(task_id)
            return {"status": "cancelled", "task_id": task_id, "event_id": event["event_id"], **outcome}

        if route_type in {"update", "reply"}:
            current_task = self.store.require_task(task_id)
            if current_task["status"] in TERMINAL_STATUSES:
                event = self.router.commit_route(turn["turn_id"], validated, task_id=None)
                spec = dict(task_spec) if task_spec else self._default_task_spec(segment_quote, turn["turn_id"])
                spec["derived_from_task_id"] = task_id
                derived = self._create_task_from_spec(spec, turn["turn_id"])
                advance = self.advance(
                    derived["task_id"],
                    {"type": "user_request", "event_id": event["event_id"], "turn_id": turn["turn_id"], "payload": trigger_payload},
                    latest_message=latest_message_from_turn(turn, segment_quote=segment_quote, segment_id=segment_id),
                )
                return {"status": "derived_task_created", "task": self.store.require_task(derived["task_id"]), "advance": advance}

        if route_type == "update":
            event = self.router.commit_route(turn["turn_id"], validated, task_id=task_id)
            advance = self.advance(
                task_id,
                {"type": "user_reply", "event_id": event["event_id"], "turn_id": turn["turn_id"], "payload": trigger_payload},
                latest_message=latest_message_from_turn(
                    turn,
                    segment_quote=segment_quote,
                    segment_id=segment_id,
                    explicit_target=validated["explicit_target"],
                ),
            )
            return {"status": "update", "task_id": task_id, "advance": advance}

        # reply
        question = self._target_question(task_id, validated)
        if question is not None and question["kind"] == "confirmation":
            return self._confirmation_reply(turn, segment, validated, question)
        return self._normal_reply(turn, segment, validated, question)

    def _target_question(self, task_id: str, decision: Mapping[str, Any]) -> dict[str, Any] | None:
        if decision.get("target_question_id"):
            return self.store.get_question(decision["target_question_id"])
        open_questions = self.store.open_questions(task_id)
        return open_questions[0] if len(open_questions) == 1 else None

    def _normal_reply(
        self,
        turn: Mapping[str, Any],
        segment: Mapping[str, Any],
        decision: Mapping[str, Any],
        question: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        task_id = decision["target_task_id"]
        current = self.store.require_task(task_id)
        segment_quote = str(segment["source"]["quote"])
        segment_id = str(segment["segment_id"])
        specs = [
            EventSpec("route_decided", dict(decision)),
        ]
        if question is not None:
            specs.append(
                EventSpec(
                    "question_answered",
                    {
                        "question_id": question["question_id"],
                        "version": question["version"],
                        "answered_by_turn_id": turn["turn_id"],
                    },
                )
            )
        specs.append(EventSpec("task_status_changed", {"status": "READY"}))
        events = self.store.commit_batch(task_id, specs, expected_revision=current["revision"], turn_id=turn["turn_id"])
        self.tts.question_answered(question["question_id"]) if question else None
        advance = self.advance(
            task_id,
            {
                "type": "user_reply",
                "event_id": events[0]["event_id"],
                "turn_id": turn["turn_id"],
                "payload": {"segment_id": segment_id},
            },
            latest_message=latest_message_from_turn(
                turn,
                segment_quote=segment_quote,
                segment_id=segment_id,
                reply_to={"question_id": question["question_id"], "version": int(question["version"])} if question else None,
                explicit_target=decision["explicit_target"],
            ),
        )
        return {"status": "reply", "task_id": task_id, "advance": advance}

    def _confirmation_reply(
        self,
        turn: Mapping[str, Any],
        segment: Mapping[str, Any],
        decision: Mapping[str, Any],
        question: Mapping[str, Any],
    ) -> dict[str, Any]:
        task_id = decision["target_task_id"]
        current = self.store.require_task(task_id)
        segment_quote = str(segment["source"]["quote"])
        segment_id = str(segment["segment_id"])
        accepted = _is_affirmative(normalize_text(segment_quote))
        denied = _is_negative(normalize_text(segment_quote))
        proposal = self.permissions.verify(
            question_id=question["question_id"],
            question_version=int(question["version"]),
            registry_version=self.registry.version,
            task_revision=current["revision"],
        )
        if accepted:
            call = proposal["call"]
            call_id = self.store.next_call_id()
            step_id = self._next_step_id(task_id)
            capability = self.registry.capability(call["name"], call["version"])
            authorize_call(
                call,
                registry=self.registry,
                policy=self.policy,
                skill_id=proposal["skill_id"],
                mode=self._resource_mode(),
                confirmed=True,
                task_status=current["status"],
                granted_scopes=self._granted_scopes(),
            )
            keys = self.registry.resources.resource_keys(call["name"], call["arguments"])
            resource_id = self.registry.resources.resource_for_capability(call["name"]).resource_id
            intent_payload = {
                "call_id": call_id,
                "step_id": step_id,
                "capability": call["name"],
                "capability_version": call["version"],
                "arguments": call["arguments"],
                "skill_id": proposal["skill_id"],
                "resource_keys": keys,
                "idempotency_key": f"{task_id}/{step_id}/{call['name']}/1",
                "retry_policy": capability["execution"]["retry"]["policy"],
                "max_attempts": capability["execution"]["retry"]["max_attempts"],
                "meta": {
                    "resource_revisions": {resource_id: self.store.resource_revision(resource_id)},
                    "argument_sources": call.get("argument_sources", {}),
                    "proposal_id": proposal["proposal_id"],
                    "registry_version": self.registry.version,
                },
            }
            specs = [
                EventSpec("route_decided", dict(decision)),
                EventSpec(
                    "question_answered",
                    {
                        "question_id": question["question_id"],
                        "version": question["version"],
                        "answered_by_turn_id": turn["turn_id"],
                    },
                ),
                EventSpec("call_queued", intent_payload),
                EventSpec("task_status_changed", {"status": "WAITING_TOOL"}),
            ]

            def before(conn) -> None:
                self.permissions.consume(conn, proposal["proposal_id"])
                self.store.consume_budget(conn, task_id, model_steps=0, tool_calls=1)

            events = self.store.commit_batch(
                task_id,
                specs,
                expected_revision=current["revision"],
                question_versions={question["question_id"]: int(question["version"])},
                before_apply=before,
                turn_id=turn["turn_id"],
            )
            self.tts.question_answered(question["question_id"])
            return {"status": "calls_queued", "task_id": task_id, "call_id": call_id, "event_id": events[0]["event_id"]}

        # denied: cancel pending proposal, keep the task going.
        specs = [
            EventSpec("route_decided", dict(decision)),
            EventSpec(
                "question_answered",
                {
                    "question_id": question["question_id"],
                    "version": question["version"],
                    "answered_by_turn_id": turn["turn_id"],
                },
            ),
            EventSpec("task_status_changed", {"status": "READY"}),
        ]

        def before_denied(conn) -> None:
            conn.execute(
                "UPDATE proposals SET status = 'cancelled' WHERE proposal_id = ?", (proposal["proposal_id"],)
            )

        events = self.store.commit_batch(
            task_id,
            specs,
            expected_revision=current["revision"],
            question_versions={question["question_id"]: int(question["version"])},
            before_apply=before_denied,
            turn_id=turn["turn_id"],
        )
        self.tts.question_answered(question["question_id"])
        advance = self.advance(
            task_id,
            {"type": "user_reply", "event_id": events[0]["event_id"], "turn_id": turn["turn_id"], "payload": {}},
            latest_message=latest_message_from_turn(
                turn,
                segment_quote=segment_quote,
                segment_id=segment_id,
                reply_to={"question_id": question["question_id"], "version": int(question["version"])},
                explicit_target=decision["explicit_target"],
            ),
        )
        return {"status": "reply", "task_id": task_id, "advance": advance, "confirmation": "denied"}

    def _infer_route(
        self,
        turn: Mapping[str, Any],
        segment: Mapping[str, Any],
        tasks: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        explicit = segment.get("explicit_target") or infer_explicit_target(turn["text_raw"], tasks)
        if explicit:
            task_id = explicit["task_id"]
            normalized = turn["text_normalized"]
            route_type = "cancel" if any(word in normalized for word in ("hủy", "huỷ", "cancel", "dừng")) else "reply"
            open_questions = self.store.open_questions(task_id)
            question_id = open_questions[0]["question_id"] if len(open_questions) == 1 else None
            return {
                "route_type": route_type,
                "target_task_id": task_id,
                "target_question_id": question_id,
                "explicit_target": explicit,
            }
        return {
            "route_type": "new_task",
            "target_task_id": None,
            "target_question_id": None,
            "explicit_target": None,
        }

    @staticmethod
    def _clarify_text(decision: Mapping[str, Any]) -> str:
        reason = decision.get("unresolved_reason")
        if reason == "ambiguous_question":
            return "Bạn đang trả lời câu hỏi nào? Hãy nêu rõ tác vụ."
        if reason == "unknown_task":
            return "Không tìm thấy tác vụ đó. Bạn muốn áp dụng cho tác vụ nào?"
        return "Bạn muốn áp dụng yêu cầu này cho tác vụ nào?"

    # ------------------------------------------------------------------
    # Root advance
    # ------------------------------------------------------------------
    def advance(
        self,
        task_id: str,
        trigger: Mapping[str, Any],
        *,
        latest_message: Mapping[str, Any] | None = None,
        _stale_retry: int = 0,
    ) -> dict[str, Any]:
        with self._root_lock:
            task = self.store.require_task(task_id)
            if task["status"] in TERMINAL_STATUSES:
                return {"status": "noop", "reason": "terminal"}
            if task["budget"]["model_steps_remaining"] <= 0:
                self._fail_task(task, "budget_exhausted")
                return {"status": "failed", "reason_code": "budget_exhausted"}
            if latest_message and trigger["type"] in {"user_request", "user_reply"}:
                self._record_derived_observations(task_id, latest_message, trigger["event_id"])
                task = self.store.require_task(task_id)
            request_id = self.store.next_request_id()
            snapshot = self.snapshot_builder.build(
                task_id, trigger, request_id=request_id, latest_message=latest_message
            )
            validate_input(snapshot, event_exists=self.store.log.exists)
            request = self.snapshot_builder.request_metadata(request_id, snapshot)
            self.snapshot_builder.persist_request(request)
            expected_resources = {
                resource_id: self.store.resource_revision(resource_id)
                for resource_id in self.registry.resources.resources
            }
            try:
                decision = self._predict(serialize_prompt(snapshot))
                report = validate_output(
                    decision,
                    snapshot,
                    criteria=task["acceptance_criteria"],
                    verifiers=self.verifiers,
                    event_get=self.store.log.get,
                )
            except HarnessError as exc:
                return self._reject(task, snapshot, trigger, exc)
            except TimeoutError:
                return self._reject(task, snapshot, trigger, error("model_timeout", "model inference timed out"))
            return self._commit_decision(
                task,
                snapshot,
                decision,
                trigger,
                expected_resources=expected_resources,
                request=request,
                stale_retry=_stale_retry,
            )

    def _reject(
        self,
        task: Mapping[str, Any],
        snapshot: Mapping[str, Any],
        trigger: Mapping[str, Any],
        exc: HarnessError,
    ) -> dict[str, Any]:
        try:
            rejected = self.store.commit(
                task["task_id"],
                "decision_rejected",
                {
                    "reason_code": exc.code,
                    "message": str(exc),
                    "request_id": snapshot["request_id"],
                    "repair_attempt": 0,
                    "trigger_type": trigger["type"],
                },
                causation_id=snapshot["request_id"],
                before_apply=lambda conn: self.store.consume_budget(conn, task["task_id"], model_steps=1),
            )
        except HarnessError as commit_error:
            self._fail_task(task, commit_error.code)
            return {"status": "failed", "reason_code": commit_error.code}
        repair_key = f"repair.{task['task_id']}"
        repairs = int(self._meta_get(repair_key, "0"))
        if repairs >= 1:
            self._fail_task(task, exc.code)
            return {"status": "failed", "reason_code": exc.code, "event_id": rejected["event_id"]}
        self._meta_set(repair_key, "1")
        follow = self.advance(
            task["task_id"],
            {
                "type": "validation_error",
                "event_id": rejected["event_id"],
                "turn_id": trigger.get("turn_id"),
                "payload": {"reason_code": exc.code, "message": str(exc), "repair_attempt": 1},
            },
            latest_message=None,
        )
        follow["repair_attempt"] = 1
        return follow

    def _commit_decision(
        self,
        task: Mapping[str, Any],
        snapshot: Mapping[str, Any],
        decision: Mapping[str, Any],
        trigger: Mapping[str, Any],
        *,
        expected_resources: Mapping[str, int],
        request: Mapping[str, Any],
        stale_retry: int,
    ) -> dict[str, Any]:
        task_id = task["task_id"]
        branch = decision["decision"]
        kind = branch["type"]
        self._meta_set(f"repair.{task_id}", "0")
        try:
            if kind == "call_tools":
                return self._commit_calls(task, snapshot, decision, expected_resources, request)
            if kind == "ask_user":
                return self._commit_ask(task, snapshot, decision, expected_resources, request)
            if kind == "report_blocked":
                return self._commit_blocked(task, snapshot, decision, expected_resources, request)
            return self._commit_finish(task, snapshot, decision, expected_resources, request)
        except HarnessError as exc:
            if exc.code == "stale_context" and stale_retry < 2:
                self.store.commit(
                    task_id,
                    "decision_rejected",
                    {"reason_code": "stale_context", "message": exc.message, "request_id": snapshot["request_id"]},
                    causation_id=snapshot["request_id"],
                )
                return self.advance(
                    task_id,
                    {"type": "recovery", "event_id": snapshot["trigger"]["event_id"], "turn_id": snapshot["trigger"].get("turn_id"), "payload": {"call_ids": [], "classification": "stale"}},
                    latest_message=None,
                    _stale_retry=stale_retry + 1,
                )
            try:
                self.store.commit(
                    task_id,
                    "decision_rejected",
                    {
                        "reason_code": exc.code,
                        "message": exc.message,
                        "request_id": snapshot["request_id"],
                        "repair_attempt": 0,
                    },
                    causation_id=snapshot["request_id"],
                )
            except HarnessError:
                pass
            self._fail_task(task, exc.code)
            return {"status": "failed", "reason_code": exc.code}

    # ------------------------------------------------------------------
    def _commit_calls(
        self,
        task: Mapping[str, Any],
        snapshot: Mapping[str, Any],
        decision: Mapping[str, Any],
        expected_resources: Mapping[str, int],
        request: Mapping[str, Any],
    ) -> dict[str, Any]:
        task_id = task["task_id"]
        branch = decision["decision"]
        skill_id = branch.get("skill_id")
        step_map: dict[str, str] = {}
        intents: list[dict[str, Any]] = []
        for call in branch["calls"]:
            step_id = self._next_step_id(task_id)
            step_map[call["proposal_id"]] = step_id
            call_id = self.store.next_call_id()
            capability = self.registry.capability(call["name"], call["version"])
            authorize_call(
                call,
                registry=self.registry,
                policy=snapshot["policy"],
                skill_id=skill_id,
                mode=self._resource_mode(),
                task_status=task["status"],
                granted_scopes=self._granted_scopes(),
            )
            permission = self.permissions.policy_for(capability, snapshot["policy"])
            if permission == "confirmation":
                raise error(
                    "permission_denied",
                    f"capability {call['name']} requires confirmation; use ask_user with a proposal",
                )
            resource = self.registry.resources.resource_for_capability(call["name"])
            fact_provenance: dict[str, Any] = {}
            for source in call.get("argument_sources", {}).values():
                if source.get("kind") == "fact":
                    fact = next((item for item in snapshot["task"]["facts"] if item["key"] == source["ref"]), None)
                    if fact and fact.get("memory_provenance"):
                        fact_provenance[source["ref"]] = fact["memory_provenance"]
            intents.append(
                {
                    "call_id": call_id,
                    "step_id": step_id,
                    "capability": call["name"],
                    "capability_version": call["version"],
                    "arguments": call["arguments"],
                    "skill_id": skill_id,
                    "resource_keys": self.registry.resources.resource_keys(call["name"], call["arguments"]),
                    "idempotency_key": f"{task_id}/{step_id}/{call['name']}/1",
                    "depends_on": [step_map[dependency] for dependency in call["depends_on"]],
                    "retry_policy": capability["execution"]["retry"]["policy"],
                    "max_attempts": capability["execution"]["retry"]["max_attempts"],
                    "meta": {
                        "resource_revisions": {resource.resource_id: self.store.resource_revision(resource.resource_id)},
                        "argument_sources": call.get("argument_sources", {}),
                        "proposal_id": None,
                        "depends_on": [step_map[dependency] for dependency in call["depends_on"]],
                        "fact_provenance": fact_provenance,
                        "registry_version": self.registry.version,
                    },
                }
            )
        specs = [EventSpec("decision_committed", {"decision_type": "call_tools", "status": "WAITING_TOOL", "request_id": request["request_id"]})]
        specs.extend(EventSpec("call_queued", intent) for intent in intents)
        calls_count = len(intents)
        research = [
            ("search" if "search" in intent["capability"] else "fetch")
            for intent in intents
            if self.registry.resources.is_web(intent["capability"])
        ]

        def before(conn) -> None:
            self.store.consume_budget(conn, task_id, model_steps=1, tool_calls=calls_count)
            for kind in research:
                self.store.consume_budget(conn, task_id, research=kind, research_bytes=0)

        events = self.store.commit_batch(
            task_id,
            specs,
            expected_revision=snapshot["task_revision"],
            resource_revisions=expected_resources,
            before_apply=before,
            causation_id=request["request_id"],
        )
        return {
            "status": "calls_queued",
            "task_id": task_id,
            "request_id": request["request_id"],
            "snapshot_id": snapshot["snapshot_id"],
            "call_ids": [intent["call_id"] for intent in intents],
            "event_id": events[0]["event_id"],
        }

    def _commit_ask(
        self,
        task: Mapping[str, Any],
        snapshot: Mapping[str, Any],
        decision: Mapping[str, Any],
        expected_resources: Mapping[str, int],
        request: Mapping[str, Any],
    ) -> dict[str, Any]:
        task_id = task["task_id"]
        question = decision["decision"]["question"]
        kind = "confirmation" if question["purpose"] == "confirmation" else "business"
        if kind == "business" and self.store.open_questions(task_id, "business"):
            raise error("schema_invalid", "task already has an open business question")

        def before(conn) -> None:
            self.store.consume_budget(conn, task_id, model_steps=1)

        event = self.store.commit_batch(
            task_id,
            [
                EventSpec(
                    "decision_committed",
                    {"decision_type": "ask_user", "request_id": request["request_id"], "purpose": question["purpose"]},
                )
            ],
            expected_revision=snapshot["task_revision"],
            resource_revisions=expected_resources,
            before_apply=before,
            causation_id=request["request_id"],
        )[0]
        proposal_id = None
        if kind == "confirmation":
            proposal_id = self.permissions.new_proposal_id()
        question_text = question['text']
        if kind == 'confirmation' and question['proposal']['call']['name'] == 'proc.run':
            args = question['proposal']['call']['arguments']
            details = [f"Chế độ: {args['mode']}", f"Thư mục làm việc: {args['cwd']}"]
            if args['mode'] == 'argv':
                details.extend([f"Chương trình: {args['executable']}", 'Tham số: ' + json.dumps(args['argv'], ensure_ascii=False)])
            else:
                details.append('Toàn bộ PowerShell script:\n' + args['script'])
            details.append(f"Giới hạn thời gian: {args.get('timeout_s', 30)} giây")
            question_text = task['label'] + ': Bạn có xác nhận chạy lệnh sau không?\n' + '\n'.join(details)
        stored = self.questions.ask(
            task_id=task_id,
            kind=kind,
            purpose=question["purpose"],
            text=question_text,
            missing_fields=question["missing_fields"],
            argument_context=question["argument_context"],
            choices=question["choices"],
            allow_free_text=question["allow_free_text"],
            proposal_id=proposal_id,
        )
        if kind == "confirmation":
            current = self.store.require_task(task_id)
            self.permissions.park(
                proposal_id=proposal_id,
                task_id=task_id,
                skill_id=question["proposal"]["skill_id"],
                call=question["proposal"]["call"],
                registry_version=self.registry.version,
                question_id=stored["question_id"],
                question_version=int(stored["version"]),
                authorization_revision=current["revision"],
            )
        self.tts.enqueue_question(TTSItem("question", stored["text"], task_id=task_id, question_id=stored["question_id"]))
        return {
            "status": "question_asked",
            "task_id": task_id,
            "question": stored,
            "event_id": event["event_id"],
            "request_id": request["request_id"],
            "snapshot_id": snapshot["snapshot_id"],
        }

    def _commit_blocked(
        self,
        task: Mapping[str, Any],
        snapshot: Mapping[str, Any],
        decision: Mapping[str, Any],
        expected_resources: Mapping[str, int],
        request: Mapping[str, Any],
    ) -> dict[str, Any]:
        branch = decision["decision"]

        def before(conn) -> None:
            self.store.consume_budget(conn, task["task_id"], model_steps=1)

        self.store.commit_batch(
            task["task_id"],
            [
                EventSpec(
                    "decision_committed",
                    {
                        "decision_type": "report_blocked",
                        "status": "BLOCKED",
                        "reason_code": branch["reason_code"],
                        "message": branch["message"],
                        "request_id": request["request_id"],
                    },
                )
            ],
            expected_revision=snapshot["task_revision"],
            resource_revisions=expected_resources,
            before_apply=before,
            causation_id=request["request_id"],
        )
        task = self.store.require_task(task["task_id"])
        self._notify(task, outcome="blocked", message=branch["message"])
        return {"status": "blocked", "task_id": task["task_id"], "reason_code": branch["reason_code"]}

    def _commit_finish(
        self,
        task: Mapping[str, Any],
        snapshot: Mapping[str, Any],
        decision: Mapping[str, Any],
        expected_resources: Mapping[str, int],
        request: Mapping[str, Any],
    ) -> dict[str, Any]:
        branch = decision["decision"]
        task_id = task["task_id"]
        outcome = branch["outcome"]
        self._assert_can_terminate(task_id)
        status = "FAILED" if outcome == "failed" else "COMPLETED"
        specs = [
            EventSpec(
                "decision_committed",
                {"decision_type": "finish", "request_id": request["request_id"], "outcome": outcome},
            ),
            EventSpec("task_updated", {"criteria_results": branch["criteria_results"]}),
        ]
        if status == "COMPLETED":
            specs.append(
                EventSpec(
                    "task_completed_by_harness",
                    {"completion_source": "model_finish", "outcome": outcome, "message": branch["message"]},
                )
            )
        else:
            specs.append(EventSpec("task_status_changed", {"status": "FAILED", "reason_code": "finish_failed"}))

        def before(conn) -> None:
            self.store.consume_budget(conn, task_id, model_steps=1)
            # Re-check lifecycle in the same transaction as the terminal event.
            self._assert_can_terminate(task_id, conn=conn)

        self.store.commit_batch(
            task_id,
            specs,
            expected_revision=snapshot["task_revision"],
            resource_revisions=expected_resources,
            before_apply=before,
            causation_id=request["request_id"],
        )
        task = self.store.require_task(task_id)
        self._notify(task, outcome=outcome, message=branch["message"])
        return {
            "status": "finished",
            "task_id": task_id,
            "outcome": outcome,
            "completion_source": "model_finish",
            "request_id": request["request_id"],
            "snapshot_id": snapshot["snapshot_id"],
        }

    def _assert_can_terminate(self, task_id: str, *, conn=None) -> None:
        """A task cannot finish while required work is still live (H02)."""

        task = self.store.require_task(task_id)
        if task["status"] == "CANCELLING":
            raise error("schema_invalid", "cannot finish a task while cancellation is pending")
        if self.store.pending_calls(task_id):
            raise error("schema_invalid", "cannot finish while tool calls are pending")
        steps = self.store.steps_for_task(task_id)
        if any(step["status"] not in {"SUCCEEDED", "FAILED", "SKIPPED", "CANCELLED", "STOPPED"} for step in steps):
            raise error("schema_invalid", "cannot finish while steps are not terminal")
        if self.store.open_questions(task_id):
            raise error("schema_invalid", "cannot finish while questions are open")

    # ------------------------------------------------------------------
    # Auto-complete (HARNESS §17)
    # ------------------------------------------------------------------
    def maybe_auto_complete(self, task_id: str) -> dict[str, Any] | None:
        task = self.store.require_task(task_id)
        if task["status"] in TERMINAL_STATUSES or not self.policy["auto_complete_enabled"]:
            return None
        results = task.get("criteria_results") or []
        if not results:
            return None
        criteria = {item["criterion_id"]: item for item in task["acceptance_criteria"]}
        by_id = {item["criterion_id"]: item for item in results}
        for criterion_id, criterion in criteria.items():
            if not criterion["required"]:
                continue
            result = by_id.get(criterion_id)
            if result is None or result["status"] != "met":
                return None
            if not criterion.get("verifier"):
                # AC2 needs a registered verifier; free text is not enough.
                return None
        try:
            self._assert_can_terminate(task_id)
        except HarnessError:
            return None
        snapshot = self.snapshot_builder.build(
            task_id,
            {"type": "recovery", "event_id": self.store.log.last_for_task(task_id, 1)[0]["event_id"], "turn_id": None, "payload": {"call_ids": [], "classification": "completed"}},
            request_id=self.store.next_request_id(),
        )
        failed = validate_finish_evidence(
            results,
            snapshot,
            criteria=task["acceptance_criteria"],
            verifiers=self.verifiers,
            event_get=self.store.log.get,
            allowed_trust={"tool_output", "local_state"},
        )
        if failed:
            return None
        revision = task["revision"]

        def before(conn) -> None:
            self._assert_can_terminate(task_id, conn=conn)

        try:
            self.store.commit_batch(
                task_id,
                [
                    EventSpec(
                        "task_completed_by_harness",
                        {
                            "completion_source": "harness_auto",
                            "outcome": "success",
                            "message": "Hoàn tất theo tiêu chí đã xác minh.",
                        },
                    )
                ],
                expected_revision=revision,
                before_apply=before,
            )
        except HarnessError:
            return None
        task = self.store.require_task(task_id)
        self._notify(task, outcome="success", message="Hoàn tất theo tiêu chí đã xác minh.")
        return {"status": "completed", "completion_source": "harness_auto"}

    # ------------------------------------------------------------------
    # Pump: dispatch queued calls, then advance each affected task
    # ------------------------------------------------------------------
    def pump(self, *, max_rounds: int = 8, parallel: bool | None = None) -> list[dict[str, Any]]:
        outcomes: list[dict[str, Any]] = []
        if parallel is None:
            parallel = int(self.config.get("scheduler", {}).get("max_parallel_calls", 1)) > 1
        for _ in range(max_rounds):
            pending = self.scheduler.pending()
            if not pending:
                break
            affected = sorted({intent["task_id"] for intent in pending})
            self.scheduler.dispatch_pending(parallel=parallel)
            for task_id in affected:
                task = self.store.get_task(task_id)
                if task is None or task["status"] in TERMINAL_STATUSES:
                    continue
                auto = self.maybe_auto_complete(task_id)
                if auto is not None:
                    outcomes.append(auto)
                    continue
                if task["status"] == "WAITING_USER":
                    continue
                events = self.store.log.last_for_task(task_id, 1)
                if not events:
                    continue
                outcomes.append(
                    self.advance(
                        task_id,
                        {"type": "tool_result", "event_id": events[-1]["event_id"], "turn_id": None, "payload": {}},
                        latest_message=None,
                    )
                )
        # Let a task that finished while waiting still produce auto-complete.
        for task in self.store.list_tasks():
            if task["status"] not in TERMINAL_STATUSES:
                auto = self.maybe_auto_complete(task["task_id"])
                if auto is not None:
                    outcomes.append(auto)
        return outcomes

    # ------------------------------------------------------------------
    # Terminal handling
    # ------------------------------------------------------------------
    def _fail_task(self, task: Mapping[str, Any], code: str) -> None:
        current = self.store.get_task(task["task_id"])
        if current is None or current["status"] in TERMINAL_STATUSES:
            return
        try:
            self.store.set_task_status(task["task_id"], "FAILED", reason=code)
        except HarnessError:
            return
        self._notify(self.store.require_task(task["task_id"]), outcome="failed", message=f"Tác vụ thất bại: {code}.")

    def _notify(self, task: Mapping[str, Any], *, outcome: str, message: str) -> None:
        existing = self.store.db.conn.execute(
            "SELECT 1 FROM notifications WHERE task_id = ? LIMIT 1", (task["task_id"],)
        ).fetchone()
        if existing:
            return
        notification = self.responses.queue_notification(task, outcome=outcome, message=message)
        self.tts.enqueue_notification(
            TTSItem("notification", f"{notification['label']}: {message}", notification_id=notification["notification_id"], label=notification["label"]),
            now=self.clock.now().timestamp(),
        )

    # ------------------------------------------------------------------
    def cancel(self, task_id: str) -> dict[str, Any]:
        return self.recovery.cancel_task(task_id)


# ----------------------------------------------------------------------
def _is_affirmative(text: str) -> bool:
    import re

    text = text.strip()
    if text in {"có", "co", "u", "ừ", "ok", "oke", "yes"}:
        return True
    return re.search(r"(?<![\w])(đồng ý|dong y|xác nhận|xac nhan|chấp nhận|chap nhan|đúng|dung)(?![\w])", text) is not None


def _is_negative(text: str) -> bool:
    import re

    text = text.strip()
    if text in {"không", "khong", "no", "thôi", "thoi"}:
        return True
    return re.search(r"(?<![\w])(không đồng ý|khong dong y|từ chối|tu choi|hủy|huỷ|dừng)(?![\w])", text) is not None
