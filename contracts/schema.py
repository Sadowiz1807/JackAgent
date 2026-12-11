"""Closed JSON Schema loading and validation for Harness contracts.

Schemas live next to this module and are the single machine-readable source of
field names/enums.  Validation here is structural only; semantic rules
(V1–V21, S1–S20, RT1–RT6, …) stay in the owning modules.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from jsonschema import Draft202012Validator

SCHEMA_DIR = Path(__file__).resolve().parent

__all__ = ["SCHEMA_DIR", "load_schema", "validate_schema", "schema_errors"]


@lru_cache(maxsize=None)
def load_schema(name: str) -> dict[str, Any]:
    """Load ``contracts/<name>.schema.json`` (``name`` without extension)."""

    path = SCHEMA_DIR / f"{name}.schema.json"
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def schema_errors(instance: Any, name: str) -> list[str]:
    """Return human-readable structural errors (empty list means valid)."""

    validator = Draft202012Validator(load_schema(name))
    errors: Iterable = sorted(validator.iter_errors(instance), key=lambda e: list(e.path))
    return [f"/{'/'.join(str(part) for part in error.path)}: {error.message}" for error in errors]


def validate_schema(instance: Any, name: str) -> None:
    """Raise ``ValueError`` when ``instance`` does not satisfy the named schema."""

    errors = schema_errors(instance, name)
    if errors:
        raise ValueError(f"{name} invalid: " + "; ".join(errors))
