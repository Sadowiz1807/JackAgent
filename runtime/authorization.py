"""Shared authorization gate used at commit and again before dispatch (H04).

The same function is intentionally called twice: a decision can be valid when
committed and stale by the time the scheduler dispatches it (registry change,
policy change, revoked scope, task cancellation).
"""

from __future__ import annotations

from typing import Any, Mapping

from runtime.errors import error
from runtime.registry import Registry

__all__ = ["authorize_call"]

_TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "CANCELLING"}


def authorize_call(
    call: Mapping[str, Any],
    *,
    registry: Registry,
    policy: Mapping[str, Any],
    skill_id: str | None,
    mode: str = "real",
    confirmed: bool = False,
    task_status: str | None = None,
    granted_scopes: list[str] | None = None,
) -> dict[str, Any]:
    if task_status in _TERMINAL:
        raise error("permission_denied", f"task is {task_status}")
    try:
        capability = registry.capability(call["name"], call["version"])
    except Exception as exc:
        raise error("unsupported_capability", f"capability {call['name']} is not registered") from exc
    execution = capability["execution"]
    effect = execution["effect"]

    if skill_id is not None:
        try:
            skill = registry.skill(skill_id)
        except Exception as exc:
            raise error("schema_invalid", f"skill {skill_id} is not registered") from exc
        if skill.status != "validated":
            raise error("permission_denied", f"skill {skill_id} is {skill.status}, not validated")
        if skill.data.get('flow_variants'):
            from runtime.skills import validate_variant_call
            validate_variant_call(skill.data, call)
        if skill.kind == "advisory":
            raise error("permission_denied", f"advisory skill {skill_id} cannot dispatch tools")
        if call["name"] not in skill.data["allowed_capabilities"]:
            if policy.get("skill_enforcement") == "strict":
                raise error("resource_not_allowed", f"capability {call['name']} outside skill {skill_id} allowlist")
            raise error("permission_denied", "advisory enforcement is sandbox-only")

    if effect in {"destructive", "external"} and not confirmed:
        raise error("permission_denied", f"effect {effect} requires a consumed confirmation")
    if policy.get("skill_enforcement") == "advisory" and mode == "real":
        raise error("permission_denied", "advisory skill enforcement is only allowed in sandbox mode")

    resource = registry.resources.resource_for_capability(call["name"])
    if effect == "external" or registry.resources.is_web(call["name"]):
        if not policy.get("external_search_enabled", False):
            raise error("permission_denied", "external search is disabled by policy")

    scopes = set(execution.get("permission_scope", []))
    if granted_scopes is None and mode == "real" and scopes:
        raise error("permission_denied", "real mode requires explicit permission scope grants")
    if granted_scopes is not None:
        missing = scopes.difference(granted_scopes)
        if missing:
            raise error("permission_denied", f"missing permission scope(s): {sorted(missing)}")
    return capability
