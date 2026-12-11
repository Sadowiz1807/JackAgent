"""Grounding: JSON Pointer, quote→span and argument-source resolution.

The model never supplies character offsets or free-floating values; every
argument must resolve through a declared source in the snapshot (HARNESS §9.3,
V9–V10).
"""

from __future__ import annotations

from typing import Any, Mapping

from contracts.text import find_unique_span
from runtime.errors import error

__all__ = [
    "resolve_pointer",
    "iter_leaf_pointers",
    "resolve_source",
    "check_call_sources",
    "extract_quantities",
]

_UNITS = {"%": "percent", "phần trăm": "percent", "phan tram": "percent", "percent": "percent"}
_WORD_NUMBERS = {
    "không": 0,
    "mot": 1,
    "một": 1,
    "hai": 2,
    "ba": 3,
    "bốn": 4,
    "bon": 4,
    "năm": 5,
    "nam": 5,
    "sáu": 6,
    "sau": 6,
    "bảy": 7,
    "bay": 7,
    "tám": 8,
    "tam": 8,
    "chín": 9,
    "chin": 9,
    "mười": 10,
    "muoi": 10,
}


def extract_quantities(text: str) -> list[dict[str, Any]]:
    """Extract numbers + percent units from a Vietnamese utterance.

    This is a deterministic normalizer (trust=derived), not a classifier: the
    root must still reference the resulting observation as an argument source.
    """

    import re

    results: list[dict[str, Any]] = []
    for match in re.finditer(r"(?<![\w])(\d+(?:[.,]\d+)?)\s*(%|phần trăm|phan tram|percent)?", text, re.IGNORECASE):
        surface = match.group(0).strip()
        raw = match.group(1).replace(",", ".")
        value: float | int = float(raw)
        if value.is_integer():
            value = int(value)
        unit = _UNITS.get((match.group(2) or "").lower()) if match.group(2) else None
        results.append({"surface": surface, "value": value, "unit": unit})
    for match in re.finditer(r"(?<![\w])((?:[a-zA-Zà-ỹ]+)\s+(?:mươi|muoi))\s*(%|phần trăm|phan tram|percent)?", text, re.IGNORECASE):
        words = match.group(1).split()
        if len(words) == 2 and words[0].lower() in _WORD_NUMBERS:
            value = _WORD_NUMBERS[words[0].lower()] * 10
            unit = _UNITS.get((match.group(2) or "").lower()) if match.group(2) else None
            results.append({"surface": match.group(0).strip(), "value": value, "unit": unit})
    return results


def resolve_pointer(document: Any, pointer: str) -> Any:
    """RFC 6901 JSON Pointer resolution (``""`` is the document root)."""

    if pointer in ("", "/"):
        return document
    if not pointer.startswith("/"):
        raise error("grounding_invalid", f"pointer must start with '/': {pointer}")
    current = document
    for raw in pointer.split("/")[1:]:
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(current, list):
            try:
                index = int(token)
            except ValueError as exc:
                raise error("grounding_invalid", f"array index expected at {token!r}") from exc
            if index < 0 or index >= len(current):
                raise error("grounding_invalid", f"array index out of range: {pointer}")
            current = current[index]
        elif isinstance(current, Mapping):
            if token not in current:
                raise error("grounding_invalid", f"pointer not found: {pointer}")
            current = current[token]
        else:
            raise error("grounding_invalid", f"cannot descend into scalar at {token!r}")
    return current


def iter_leaf_pointers(value: Any, prefix: str = "") -> list[str]:
    """Return pointers to every leaf, plus a root pointer for empty containers."""

    if isinstance(value, Mapping):
        if not value:
            return [prefix or ""]
        pointers: list[str] = []
        for key, child in value.items():
            token = str(key).replace("~", "~0").replace("/", "~1")
            pointers.extend(iter_leaf_pointers(child, f"{prefix}/{token}"))
        return pointers
    if isinstance(value, list):
        if not value:
            return [prefix or ""]
        pointers = []
        for index, child in enumerate(value):
            pointers.extend(iter_leaf_pointers(child, f"{prefix}/{index}"))
        return pointers
    return [prefix or ""]


def _source_value(source: Mapping[str, Any], snapshot: Mapping[str, Any]) -> tuple[Any, str]:
    kind = source.get("kind")
    ref = source.get("ref")
    if kind == "obs":
        observation = next((item for item in snapshot["observations"] if item["id"] == ref), None)
        if observation is None:
            raise error("grounding_invalid", f"unknown observation {ref}")
        value = resolve_pointer(observation["data"], source.get("pointer", ""))
        return value, f"obs:{ref}"
    if kind == "msg_span":
        message = snapshot.get("latest_message")
        if message is None or ref != message["id"]:
            raise error("grounding_invalid", f"unknown message {ref}")
        span = find_unique_span(message["text_raw"], source.get("quote", ""))
        if span is None:
            raise error("grounding_invalid", "message quote is missing or ambiguous")
        return source["quote"], f"msg:{ref}"
    if kind == "fact":
        fact = next((item for item in snapshot["task"]["facts"] if item["key"] == ref), None)
        if fact is None:
            raise error("grounding_invalid", f"unknown fact {ref}")
        value = resolve_pointer(fact["value"], source.get("pointer", ""))
        return value, f"fact:{ref}"
    if kind == "capability_default":
        capability = next((item for item in snapshot["capabilities"] if item["name"] == ref), None)
        if capability is None:
            raise error("grounding_invalid", f"unknown capability {ref}")
        return _LOOKUP_DEFAULT, f"default:{ref}"
    raise error("grounding_invalid", f"unknown source kind {kind}")


class _LookupDefault:
    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "<capability_default>"


_LOOKUP_DEFAULT = _LookupDefault()


def resolve_source(source: Mapping[str, Any], snapshot: Mapping[str, Any]) -> tuple[Any, str]:
    return _source_value(source, snapshot)


def check_call_sources(call: Mapping[str, Any], snapshot: Mapping[str, Any]) -> None:
    """V9/V10: every argument leaf is grounded and matches its declared source."""

    arguments = call["arguments"]
    sources = call.get("argument_sources", {})
    capability = next((item for item in snapshot["capabilities"] if item["name"] == call["name"]), None)
    if capability is None:
        raise error("unsupported_capability", f"capability {call['name']} not in snapshot")

    for pointer in ([] if arguments == {} else iter_leaf_pointers(arguments)):
        source = sources.get(pointer)
        if source is None:
            # Allow a schema default to stand in for an explicit source.
            schema = capability.get("input_schema", {})
            try:
                expected = resolve_pointer(arguments, pointer)
            except Exception:  # pragma: no cover - defensive
                expected = None
            default = _schema_default(schema, pointer)
            if default is not _MISSING and expected == default:
                continue
            raise error("grounding_invalid", f"argument {pointer or '/'} has no source")
        value, _origin = resolve_source(source, snapshot)
        if value is _LOOKUP_DEFAULT:
            schema = capability.get("input_schema", {})
            default = _schema_default(schema, pointer)
            if default is _MISSING:
                raise error("grounding_invalid", f"capability {call['name']} declares no default for {pointer}")
            value = default
        actual = resolve_pointer(arguments, pointer)
        if value != actual:
            raise error(
                "grounding_invalid",
                f"argument {pointer or '/'} value {actual!r} does not match source {value!r}",
            )


_MISSING = object()


def _schema_default(schema: Mapping[str, Any], pointer: str) -> Any:
    node: Any = schema
    if pointer in ("", "/"):
        return schema.get("default", _MISSING)
    for raw in pointer.split("/")[1:]:
        token = raw.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, Mapping):
            return _MISSING
        if "properties" in node and token in node["properties"]:
            node = node["properties"][token]
        elif "items" in node and token.isdigit():
            node = node["items"]
        else:
            return _MISSING
    if isinstance(node, Mapping) and "default" in node:
        return node["default"]
    return _MISSING
