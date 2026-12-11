"""Runtime configuration loading and validation.

Paths in config are project-relative (SKILL.md P1–P2).  Unknown fields are
rejected so a typo cannot silently enable/disable a policy.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from contracts.schema import load_schema
from jsonschema import Draft202012Validator
from runtime.errors import error
from runtime.snapshot import DEFAULT_POLICY

__all__ = ["DEFAULT_CONFIG", "load_config", "validate_config"]

DEFAULT_CONFIG: dict[str, Any] = {
    "model": {"model_version": "fake-root/0.0.0", "context_limit_tokens": 6144, "max_new_tokens": 512},
    "policy": dict(DEFAULT_POLICY),
    "budget": {
        "model_steps": 12,
        "tool_calls": 20,
        "research_search": 1,
        "research_fetch": 3,
        "research_bytes": 600000,
    },
    "scheduler": {"lease_ttl_s": 30, "executor_workers": 4, "max_parallel_calls": 1},
    "resources": {"mode": "real"},
    "security": {"granted_permission_scopes": None},
    "recovery": {"expire_confirmations_on_start": True},
    "skills_top_k": 8,
}

_ALLOWED_TOP = set(DEFAULT_CONFIG)


def _merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config(path: str | Path | None, project_root: str | Path) -> dict[str, Any]:
    config = json.loads(json.dumps(DEFAULT_CONFIG))
    if path is not None:
        file = Path(path)
        if not file.is_absolute():
            file = Path(project_root) / file
        if not file.exists():
            raise error("schema_invalid", f"config file not found: {file}")
        with file.open("r", encoding="utf-8") as handle:
            overrides = json.load(handle)
        if not isinstance(overrides, dict):
            raise error("schema_invalid", "config must be a JSON object")
        unknown = set(overrides) - _ALLOWED_TOP
        if unknown:
            raise error("schema_invalid", f"unknown config field(s): {sorted(unknown)}")
        config = _merge(config, overrides)
    validate_config(config)
    return config


def validate_config(config: Mapping[str, Any]) -> None:
    policy_schema = load_schema("root-step-2.0")["$defs"]["policy"]
    errors = sorted(Draft202012Validator(policy_schema).iter_errors(config["policy"]), key=lambda item: list(item.path))
    if errors:
        raise error("schema_invalid", f"policy invalid: {errors[0].message}")
    budget = config["budget"]
    for key in ("model_steps", "tool_calls", "research_search", "research_fetch", "research_bytes"):
        if key not in budget or not isinstance(budget[key], int) or budget[key] < 0:
            raise error("schema_invalid", f"budget.{key} must be a non-negative integer")
    if not isinstance(config["model"]["model_version"], str) or not config["model"]["model_version"]:
        raise error("schema_invalid", "model.model_version required")
    if int(config["model"]["context_limit_tokens"]) < 256:
        raise error("schema_invalid", "context_limit_tokens too small")
    if int(config["model"]["max_new_tokens"]) >= int(config["model"]["context_limit_tokens"]):
        raise error("schema_invalid", "model.max_new_tokens must be smaller than context_limit_tokens")
    if config["resources"]["mode"] not in {"real", "fake"}:
        raise error("schema_invalid", "resources.mode must be real or fake")
    scopes = config["security"]["granted_permission_scopes"]
    if scopes is not None and (not isinstance(scopes, list) or not all(isinstance(item, str) for item in scopes)):
        raise error("schema_invalid", "security.granted_permission_scopes must be null or list[str]")
    if not isinstance(config["recovery"]["expire_confirmations_on_start"], bool):
        raise error("schema_invalid", "recovery.expire_confirmations_on_start must be boolean")
    for key in ("lease_ttl_s", "executor_workers", "max_parallel_calls"):
        if int(config["scheduler"][key]) < 1:
            raise error("schema_invalid", f"scheduler.{key} must be >= 1")
