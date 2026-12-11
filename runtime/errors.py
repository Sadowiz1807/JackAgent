"""Closed error codes for the Harness (HARNESS.md §14.1)."""

from __future__ import annotations

from typing import Any

__all__ = ["HarnessError", "ERROR_CODES", "RETRYABLE", "error"]

# code -> retryable per HARNESS §14.1
RETRYABLE: dict[str, bool] = {
    "schema_invalid": True,
    "argument_invalid": True,
    "grounding_invalid": True,
    "evidence_invalid": True,
    "unsupported_capability": False,
    "unsupported_success": True,
    "stale_context": True,
    "context_overflow": False,
    "permission_denied": False,
    "budget_exhausted": False,
    "loop_detected": False,
    "tool_timeout": True,
    "tool_failed": True,
    "unknown_side_effect": False,
    "model_timeout": True,
    "contract_version_mismatch": False,
    "resource_not_allowed": False,
    "skill_invalid": False,
    "skill_required": True,
    "registry_version_mismatch": False,
    "model_version_mismatch": False,
    "turn_empty": False,
}

ERROR_CODES = tuple(RETRYABLE)


class HarnessError(Exception):
    """Deterministic rejection raised inside the Harness."""

    def __init__(self, code: str, message: str, *, details: Any = None) -> None:
        if code not in RETRYABLE:
            raise ValueError(f"unknown Harness error code: {code}")
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = details
        self.retryable = RETRYABLE[code]


def error(code: str, message: str, **details: Any) -> HarnessError:
    return HarnessError(code, message, details=details or None)
