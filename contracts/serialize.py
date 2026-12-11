"""Serialization for Harness contracts (HARNESS.md §3.3).

Two serializers exist on purpose and must not be mixed:

* ``serialize_canonical`` — hashing/comparison/storage. Keys sorted by code
  point, no whitespace, UTF-8, NaN rejected.
* ``serialize_prompt`` — prompt text for the root model. Top-level field order
  is fixed by HARNESS §8.2 so the prefix cache stays stable across steps.

Only the standard library is used here; this package must not import runtime,
model or resource code (ARCHITETURE §16.4).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

__all__ = [
    "PROMPT_ORDER",
    "canonical_json",
    "serialize_canonical",
    "serialize_prompt",
    "sha256_hex",
    "snapshot_id",
    "arguments_hash",
]

# HARNESS.md §8.2 — do not reorder.
PROMPT_ORDER: tuple[str, ...] = (
    "schema_version",
    "request_id",
    "task_id",
    "task_revision",
    "snapshot_id",
    "policy",
    "task",
    "skills",
    "capabilities",
    "observations",
    "retrieved_memory",
    "recent_steps",
    "latest_message",
    "budget",
    "trigger",
)


def canonical_json(value: Any) -> str:
    """Return the canonical JSON encoding of ``value`` (no whitespace, sorted)."""

    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def serialize_canonical(value: Any) -> str:
    """Public alias used by contract tests and dataset conversion."""

    return canonical_json(value)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def snapshot_id(root_step: Mapping[str, Any]) -> str:
    """``snap_`` + sha256 of the canonical input without top-level ``snapshot_id``."""

    body = {key: value for key, value in root_step.items() if key != "snapshot_id"}
    return "snap_" + sha256_hex(canonical_json(body))[:12]


def arguments_hash(arguments: Mapping[str, Any]) -> str:
    """Hash of validated call arguments (HARNESS §11.2 P2)."""

    return sha256_hex(canonical_json(arguments))


def serialize_prompt(root_step: Mapping[str, Any]) -> str:
    """Serialize a ``root-step/2.0`` mapping in the fixed §8.2 field order.

    The caller is expected to have validated the input already.  Unknown
    top-level fields are ignored here (the validator is the gate), while known
    fields keep the documented order.  Nested objects use insertion order,
    which the snapshot builder keeps deterministic.
    """

    ordered: dict[str, Any] = {}
    for key in PROMPT_ORDER:
        if key in root_step:
            ordered[key] = root_step[key]
    return json.dumps(ordered, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
