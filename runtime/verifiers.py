"""Criterion verifiers (H01/H02).

A finish or auto-complete claim is only accepted when the evidence is bound to
the criterion: correct observation source, verified provenance pointing at a
successful call event, and — for declarative verifiers — the expected resource
key/pointer/value or citation content.

Verifier config is internal to the task store and is stripped from the public
``root-step/2.0`` projection, so the model never sees a hidden oracle value.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping

from runtime.clock import parse_iso
from runtime.resolve import resolve_pointer

__all__ = ["VerifierRegistry", "VerifierResult", "verify_criterion", "public_criterion"]


@dataclass
class VerifierResult:
    ok: bool
    reason: str = ""


_VERIFIER = Callable[[Mapping[str, Any], list[str], Mapping[str, Any], Callable[[str], Any] | None], VerifierResult]


class VerifierRegistry:
    def __init__(self) -> None:
        self._callables: dict[tuple[str, str], Callable[..., VerifierResult]] = {}

    def register(self, task_id: str, criterion_id: str, verifier: Callable[..., VerifierResult]) -> None:
        self._callables[(task_id, criterion_id)] = verifier

    def get(self, task_id: str, criterion_id: str) -> Callable[..., VerifierResult] | None:
        return self._callables.get((task_id, criterion_id))

    def verify(
        self,
        task_id: str,
        criterion: Mapping[str, Any],
        refs: list[str],
        snapshot: Mapping[str, Any],
        event_get: Callable[[str], Any] | None = None,
    ) -> VerifierResult:
        custom = self.get(task_id, criterion["criterion_id"])
        if custom is not None:
            return custom(criterion, refs, snapshot, event_get)
        return verify_criterion(criterion, refs, snapshot, event_get)


def public_criterion(criterion: Mapping[str, Any]) -> dict[str, Any]:
    """Project only the contract fields; ``verifier`` stays internal."""

    return {
        key: criterion[key]
        for key in ("criterion_id", "text", "required", "kind", "verification")
        if key in criterion
    }


def verify_criterion(
    criterion: Mapping[str, Any],
    refs: list[str],
    snapshot: Mapping[str, Any],
    event_get: Callable[[str], Any] | None = None,
) -> VerifierResult:
    if not refs:
        return VerifierResult(False, "no evidence refs")
    observations = {item["id"]: item for item in snapshot["observations"]}
    config = criterion.get("verifier")
    if not isinstance(config, Mapping):
        return VerifierResult(False, "criterion has no registered verifier")
    kind = config.get("kind")
    last_reason = f"no evidence matches criterion verifier {kind!r}"
    for ref in refs:
        observation = observations.get(ref)
        if observation is None:
            last_reason = f"evidence ref {ref} is not an observation"
            continue
        result = _verify_observation(criterion, config, observation, snapshot, event_get)
        if result.ok:
            return result
        last_reason = result.reason
    return VerifierResult(False, last_reason)


def _verify_observation(
    criterion: Mapping[str, Any],
    config: Mapping[str, Any],
    observation: Mapping[str, Any],
    snapshot: Mapping[str, Any],
    event_get: Callable[[str], Any] | None,
) -> VerifierResult:
    kind = config.get("kind")
    if kind in {"observation", "observation_provenance"}:
        if observation.get("trust") not in {"tool_output", "local_state"}:
            return VerifierResult(False, "observation trust is not tool/local state")
        if "resource" not in observation:
            return VerifierResult(False, "observation has no resource binding")
        verification = observation.get("verification") or {}
        if verification.get("status") != "verified" or verification.get("method") not in {"readback", "output_assert"}:
            return VerifierResult(False, "observation is not verified by readback/output_assert")
        source_events = verification.get("source_event_ids") or observation.get("source_event_ids") or []
        if not source_events:
            return VerifierResult(False, "verification has no source event")
        if event_get is not None:
            matched_result = False
            for event_id in source_events:
                event = event_get(event_id)
                if event is None:
                    return VerifierResult(False, f"unknown evidence event {event_id}")
                if event.get("task_id") != snapshot["task_id"]:
                    return VerifierResult(False, "evidence event belongs to another task")
                if event.get("type") != "call_result":
                    if event.get("type") == "call_reconciled":
                        continue  # Recovery also includes its successful call_result.
                    return VerifierResult(False, "evidence event is not a call result")
                payload = event.get("payload", {})
                if payload.get("status") != "succeeded":
                    return VerifierResult(False, "evidence event is not a successful call result")
                if payload.get("observation_id") != observation.get("id"):
                    return VerifierResult(False, "call result belongs to another observation")
                if payload.get("data") != observation.get("data"):
                    return VerifierResult(False, "observation data differs from call result")
                result_verification = payload.get("verification") or {}
                if result_verification.get("status") != "verified" or result_verification.get("method") != verification.get("method"):
                    return VerifierResult(False, "call result does not attest observation verification")
                matched_result = True
            if not matched_result:
                return VerifierResult(False, "no successful bound call result")
        if int(observation.get("revision", 0)) > int(snapshot["task_revision"]):
            return VerifierResult(False, "observation revision is from the future")
        minimum = config.get("min_revision")
        if minimum is not None and int(observation.get("revision", 0)) < int(minimum):
            return VerifierResult(False, "observation is stale for this criterion")
        if kind == "observation":
            expected_resource = config.get("resource_key")
            if expected_resource and observation["resource"].get("key") != expected_resource:
                return VerifierResult(False, "observation resource key does not match criterion")
            pointer = config.get("pointer", "")
            expected = config.get("equals", _MISSING)
            if expected is not _MISSING:
                try:
                    actual = resolve_pointer(observation.get("data", {}), pointer)
                except Exception:
                    return VerifierResult(False, "observation pointer does not resolve")
                if actual != expected:
                    return VerifierResult(False, f"observation value {actual!r} != expected {expected!r}")
        return VerifierResult(True, "verified observation matches criterion")
    if kind == "citation":
        if observation.get("trust") != "web":
            return VerifierResult(False, "citation evidence must be a web observation")
        data = observation.get("data", {})
        citation = data.get("citation") if isinstance(data, Mapping) else None
        if not isinstance(citation, Mapping):
            return VerifierResult(False, "observation has no citation")
        source_ref = citation.get("source_ref")
        quote = citation.get("quote")
        fetched_at = citation.get("fetched_at")
        if not source_ref or not quote or not fetched_at:
            return VerifierResult(False, "citation needs source_ref/fetched_at/quote")
        try:
            parse_iso(str(fetched_at))
        except ValueError:
            return VerifierResult(False, "citation fetched_at is not a UTC timestamp")
        content = " ".join(
            str(data.get(key, "")) for key in ("text", "content", "snippet", "title") if data.get(key)
        )
        if not content:
            return VerifierResult(False, "citation source has no fetched content")
        if str(quote) not in content:
            return VerifierResult(False, "citation quote is not present in fetched content")
        expected_source = config.get("source_ref")
        if expected_source and source_ref != expected_source:
            return VerifierResult(False, "citation source_ref does not match criterion")
        expected_quote = config.get("quote_contains")
        if expected_quote and str(expected_quote) not in str(quote):
            return VerifierResult(False, "citation quote does not support the criterion")
        return VerifierResult(True, "citation content supports the criterion")
    return VerifierResult(False, f"unknown verifier kind {kind!r}")


class _Missing:
    pass


_MISSING = _Missing()
