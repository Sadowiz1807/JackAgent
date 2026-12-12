"""Root input and root output validation (HARNESS.md §8, §9.4).

The validator is the only place V1–V21 live.  It never repairs the model
output, never drops arguments and never guesses a value.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from jsonschema import Draft202012Validator

from contracts.schema import validate_schema
from runtime.errors import HarnessError, error
from runtime.resolve import check_call_sources, iter_leaf_pointers
from runtime.verifiers import VerifierRegistry, verify_criterion

__all__ = ["ValidationReport", "validate_input", "validate_output", "validate_finish_evidence", "reference_set"]


@dataclass
class ValidationReport:
    decision: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


def reference_set(snapshot: Mapping[str, Any]) -> set[str]:
    refs: set[str] = set()
    message = snapshot.get("latest_message")
    if message:
        refs.add(message["id"])
    for observation in snapshot["observations"]:
        refs.add(observation["id"])
    for memory in snapshot["retrieved_memory"]:
        refs.add(memory["memory_id"])
    for step in snapshot["task"]["steps"]:
        refs.add(step["step_id"])
    for question in snapshot["task"]["open_questions"]:
        refs.add(question["question_id"])
    for fact in snapshot["task"]["facts"]:
        refs.add(fact["key"])
    return refs


def validate_input(
    snapshot: Mapping[str, Any],
    *,
    event_exists: Callable[[str], bool] | None = None,
) -> None:
    validate_schema(snapshot, 'root-step-2.1' if snapshot.get('schema_version') == 'root-step/2.1' else 'root-step-2.0')
    task = snapshot["task"]
    if task["task_id"] != snapshot["task_id"]:
        raise error("schema_invalid", "task.task_id does not echo task_id")
    if task["revision"] != snapshot["task_revision"]:
        raise error("schema_invalid", "task.revision does not echo task_revision")
    trigger_type = snapshot["trigger"]["type"]
    if trigger_type not in {"user_request", "user_reply"} and snapshot["latest_message"] is not None:
        raise error("schema_invalid", "latest_message must be null for non-user triggers")
    if trigger_type in {"user_request", "user_reply"} and snapshot["latest_message"] is None:
        raise error("schema_invalid", "latest_message required for user triggers")
    for observation in snapshot["observations"]:
        if not observation["source_event_ids"]:
            raise error("schema_invalid", "observation requires source_event_ids")
        if event_exists is not None:
            missing = [event_id for event_id in observation["source_event_ids"] if not event_exists(event_id)]
            if missing:
                raise error("evidence_invalid", f"observation references unknown events: {missing}")
        if observation["trust"] in {"local_state", "tool_output"} and "resource" not in observation:
            raise error("schema_invalid", "OS/tool observation requires resource{key,revision}")
    for skill in snapshot["skills"]:
        if skill["kind"] == "advisory" and (skill["steps"] or skill["allowed_capabilities"]):
            raise error("schema_invalid", f"advisory skill {skill['skill_id']} must have empty steps/allowlist")
    for capability in snapshot["capabilities"]:
        if "executor_binding" in capability or "permission_scope" in capability:
            raise error("schema_invalid", "capability public view leaks executor binding/permission scope")


def _capability(snapshot: Mapping[str, Any], name: str, version: str | None = None) -> dict[str, Any]:
    for capability in snapshot["capabilities"]:
        if capability["name"] == name and (version is None or capability["version"] == version):
            return capability
    raise error("unsupported_capability", f"capability {name}@{version or '*'} not in snapshot")


def _skill(snapshot: Mapping[str, Any], skill_id: str) -> dict[str, Any]:
    for skill in snapshot["skills"]:
        if skill["skill_id"] == skill_id:
            return skill
    raise error("schema_invalid", f"skill {skill_id} not in snapshot")


def _validate_call(
    call: Mapping[str, Any],
    snapshot: Mapping[str, Any],
    *,
    skill_id: str | None,
) -> None:
    capability = _capability(snapshot, call["name"], call["version"])
    schema = capability["input_schema"]
    validator = Draft202012Validator(schema)
    argument_errors = sorted(validator.iter_errors(call["arguments"]), key=lambda item: list(item.path))
    if argument_errors:
        first = argument_errors[0]
        raise error("argument_invalid", f"arguments invalid at /{'/'.join(map(str, first.path))}: {first.message}")
    required = schema.get("required", [])
    properties = schema.get("properties", {})
    for name in required:
        if name not in call["arguments"] and "default" not in properties.get(name, {}):
            raise error("argument_invalid", f"missing required argument {name}")
    check_call_sources(call, snapshot)
    effect = capability["execution"]["effect"]
    if effect != "read" and not skill_id:
        raise error("skill_required", f"call {call['name']} has effect {effect} but no skill_id")
    if skill_id is not None:
        skill = _skill(snapshot, skill_id)
        if skill.get('flow_variants'):
            from runtime.skills import validate_variant_call
            validate_variant_call(skill, call)
        if call["name"] not in skill["allowed_capabilities"]:
            if snapshot["policy"]["skill_enforcement"] == "strict":
                raise error(
                    "resource_not_allowed",
                    f"capability {call['name']} is outside skill {skill_id} allowlist",
                )
            # advisory mode only warns; permission gate is still enforced elsewhere


def _criterion_map(snapshot: Mapping[str, Any], criteria: list[Mapping[str, Any]] | None) -> dict[str, Mapping[str, Any]]:
    source = criteria if criteria is not None else snapshot["task"]["acceptance_criteria"]
    return {item["criterion_id"]: item for item in source}


def _verify_criterion(
    criterion: Mapping[str, Any],
    refs: list[str],
    snapshot: Mapping[str, Any],
    verifiers: VerifierRegistry | None,
    event_get: Callable[[str], Any] | None,
) -> tuple[bool, str]:
    if verifiers is not None:
        result = verifiers.verify(snapshot["task_id"], criterion, refs, snapshot, event_get)
    else:
        result = verify_criterion(criterion, refs, snapshot, event_get)
    return result.ok, result.reason


def validate_finish_evidence(
    criteria_results: list[Mapping[str, Any]],
    snapshot: Mapping[str, Any],
    *,
    criteria: list[Mapping[str, Any]] | None = None,
    verifiers: VerifierRegistry | None = None,
    event_get: Callable[[str], Any] | None = None,
    allowed_trust: set[str] | None = None,
) -> list[str]:
    """Return failed criterion ids for a *success* finish (V16 / AC2).

    A required criterion without a verifier always fails: the Harness never
    invents a target binding from free text.
    """

    criteria_map = _criterion_map(snapshot, criteria)
    observations = {item["id"]: item for item in snapshot["observations"]}
    failed: list[str] = []
    for result in criteria_results:
        criterion = criteria_map.get(result["criterion_id"])
        if criterion is None:
            continue
        if result["status"] == "met" and criterion["required"]:
            if allowed_trust is not None:
                used = [observations.get(ref) for ref in result["evidence_refs"]]
                used = [item for item in used if item is not None]
                if not used or any(item.get("trust") not in allowed_trust for item in used):
                    failed.append(result["criterion_id"])
                    continue
            ok, _reason = _verify_criterion(
                criterion, list(result["evidence_refs"]), snapshot, verifiers, event_get
            )
            if not ok:
                failed.append(result["criterion_id"])
    return failed


def validate_output(
    decision: Mapping[str, Any],
    snapshot: Mapping[str, Any],
    *,
    criteria: list[Mapping[str, Any]] | None = None,
    verifiers: VerifierRegistry | None = None,
    event_get: Callable[[str], Any] | None = None,
) -> ValidationReport:
    # V1 — closed envelope
    try:
        validate_schema(decision, "root-decision-2.0")
    except ValueError as exc:
        raise error("schema_invalid", str(exc)) from exc

    # V2 — echo
    if (
        decision["request_id"] != snapshot["request_id"]
        or decision["task_id"] != snapshot["task_id"]
        or decision["task_revision"] != snapshot["task_revision"]
        or decision["schema_version"] != "root-decision/2.0"
    ):
        raise error("schema_invalid", "decision does not echo request_id/task_id/task_revision")

    # V3 — union branch
    branch = decision["decision"]
    if branch["type"] not in {"ask_user", "call_tools", "report_blocked", "finish"}:
        raise error("schema_invalid", f"unknown decision type {branch['type']}")
    # V17 — no hidden state/secrets/CoT anywhere in the decision
    _reject_forbidden_keys(branch)

    # V4 — evidence refs
    known = reference_set(snapshot)
    unknown = [ref for ref in decision["evidence_refs"] if ref not in known]
    if unknown:
        raise error("evidence_invalid", f"evidence refs not in snapshot: {unknown}")

    task = snapshot["task"]
    warnings: list[str] = []

    if branch["type"] == "call_tools":
        # V5
        proposal_ids = [call["proposal_id"] for call in branch["calls"]]
        if len(proposal_ids) != len(set(proposal_ids)):
            raise error("schema_invalid", "duplicate proposal_id in calls")
        # V11 (DAG) — check before per-call validation for a clear error
        proposal_set = set(proposal_ids)
        for call in branch["calls"]:
            if call["proposal_id"] in call["depends_on"]:
                raise error("schema_invalid", "call cannot depend on itself")
            if any(dep not in proposal_set for dep in call["depends_on"]):
                raise error("schema_invalid", "depends_on references unknown proposal_id")
        _assert_acyclic(branch["calls"])
        # V19
        skill_id = branch.get("skill_id")
        if skill_id is not None:
            _skill(snapshot, skill_id)
        # V6–V10, V12, V20–V21
        for call in branch["calls"]:
            _validate_call(call, snapshot, skill_id=skill_id)
        return ValidationReport(dict(decision), warnings)

    if branch["type"] == "ask_user":
        question = branch["question"]
        # V13
        if task["label"] not in question["text"]:
            raise error("schema_invalid", "question.text must contain task.label")
        # V18
        missing = question["missing_fields"]
        context = question["argument_context"]
        if bool(missing) != (context is not None):
            raise error("schema_invalid", "missing_fields and argument_context must both be set or both empty")
        if missing:
            capability = _capability(snapshot, context["name"], context["version"])
            properties = capability["input_schema"].get("properties", {})
            for pointer in missing:
                token = pointer.lstrip("/").split("/")[0]
                if token not in properties:
                    raise error("schema_invalid", f"missing field {pointer} is not in capability input_schema")
        # V14
        proposal = question.get("proposal")
        if question["purpose"] == "confirmation":
            if proposal is None:
                raise error("permission_denied", "confirmation requires an inline proposal")
            _reject_model_confirmation_fields(branch)
            effect = _capability(snapshot, proposal["call"]["name"], proposal["call"]["version"])["execution"]["effect"]
            if effect not in snapshot["policy"]["confirmation_required_effects"]:
                raise error("permission_denied", f"effect {effect} does not require confirmation")
            skill_id = proposal.get("skill_id")
            if effect != "read" and not skill_id:
                raise error("skill_required", "confirmation proposal needs skill_id for non-read effect")
            if skill_id is not None:
                _skill(snapshot, skill_id)
            call = dict(proposal["call"])
            call.setdefault("proposal_id", "proposal")
            call.setdefault("depends_on", [])
            _validate_call(call, snapshot, skill_id=skill_id)
        elif proposal is not None:
            raise error("schema_invalid", "proposal is only allowed for confirmation questions")
        return ValidationReport(dict(decision), warnings)

    if branch["type"] == "report_blocked":
        return ValidationReport(dict(decision), warnings)

    # finish
    criteria_map = _criterion_map(snapshot, criteria)
    results = branch["criteria_results"]
    seen: list[str] = []
    for result in results:
        criterion_id = result["criterion_id"]
        if criterion_id not in criteria_map:
            raise error("schema_invalid", f"unknown criterion {criterion_id}")
        if criterion_id in seen:
            raise error("schema_invalid", f"duplicate criterion result {criterion_id}")
        seen.append(criterion_id)
    required = {cid for cid, item in criteria_map.items() if item["required"]}
    if set(seen) != required:
        raise error("schema_invalid", f"criteria_results must cover required criteria exactly once: {sorted(required)}")
    # V16 — success needs a verifier-backed, provenance-checked observation.
    if branch["outcome"] == "success":
        for result in results:
            criterion = criteria_map[result["criterion_id"]]
            if result["status"] != "met":
                raise error("unsupported_success", f"required criterion {result['criterion_id']} is not met")
            ok, reason = _verify_criterion(criterion, list(result["evidence_refs"]), snapshot, verifiers, event_get)
            if not ok:
                raise error(
                    "unsupported_success",
                    f"criterion {result['criterion_id']} lacks verified evidence: {reason}",
                )
    # V17
    _reject_forbidden_keys(branch)
    return ValidationReport(dict(decision), warnings)


def _assert_acyclic(calls: list[Mapping[str, Any]]) -> None:
    graph = {call["proposal_id"]: list(call["depends_on"]) for call in calls}
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visited:
            return
        if node in visiting:
            raise error("schema_invalid", "depends_on contains a cycle")
        visiting.add(node)
        for dependency in graph.get(node, []):
            visit(dependency)
        visiting.discard(node)
        visited.add(node)

    for node in graph:
        visit(node)


def _reject_model_confirmation_fields(branch: Mapping[str, Any]) -> None:
    forbidden = {"confirms", "arguments_hash", "token", "expires_at", "binding"}
    stack: list[Any] = [branch]
    while stack:
        node = stack.pop()
        if isinstance(node, Mapping):
            bad = forbidden.intersection(node)
            if bad:
                raise error("permission_denied", f"model must not supply {sorted(bad)}")
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)


def _reject_forbidden_keys(branch: Mapping[str, Any]) -> None:
    forbidden = {"state_after", "secret", "hidden_criteria", "chain_of_thought", "reasoning"}
    stack: list[Any] = [branch]
    while stack:
        node = stack.pop()
        if isinstance(node, Mapping):
            bad = forbidden.intersection(node)
            if bad:
                raise error("contract_version_mismatch", f"forbidden field(s): {sorted(bad)}")
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
