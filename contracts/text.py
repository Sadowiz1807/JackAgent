"""Unicode-safe text helpers for Harness contracts (HARNESS §3.2)."""

from __future__ import annotations

import unicodedata

__all__ = ["normalize_text", "find_unique_span", "codepoint_len"]

_TRAILING_PUNCTUATION = " \t\r\n.!?;:,…"


def normalize_text(text: str) -> str:
    """NFC + lowercase + strip trailing punctuation. Matching only, never storage."""

    normalized = unicodedata.normalize("NFC", text).lower()
    return normalized.rstrip(_TRAILING_PUNCTUATION)


def codepoint_len(text: str) -> int:
    return len(text)


def find_unique_span(text: str, quote: str) -> tuple[int, int] | None:
    """Locate ``quote`` in ``text`` by Unicode code point.

    Returns ``(start, end)`` with an exclusive end, or ``None`` when the quote
    is missing/ambiguous.  The model only supplies a quote; the Harness owns the
    offsets (AG-15).
    """

    if not quote:
        return None
    first = text.find(quote)
    if first < 0:
        return None
    if text.find(quote, first + 1) >= 0:
        return None
    return first, first + len(quote)
