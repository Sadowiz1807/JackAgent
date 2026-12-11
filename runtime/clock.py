"""Clocks.  Runtime code never calls ``datetime.now`` directly, so tests and
replay can pin time deterministically.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

__all__ = ["Clock", "SystemClock", "FixedClock", "to_iso", "parse_iso"]


def to_iso(moment: datetime) -> str:
    """ISO-8601 UTC with milliseconds and a trailing ``Z`` (HARNESS §3.2)."""

    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def parse_iso(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


class Clock:
    def now(self) -> datetime:  # pragma: no cover - protocol
        raise NotImplementedError

    def now_iso(self) -> str:
        return to_iso(self.now())


class SystemClock(Clock):
    def now(self) -> datetime:
        return datetime.now(timezone.utc)


@dataclass
class FixedClock(Clock):
    """Deterministic clock that advances by ``step_ms`` on every read (optional)."""

    current: datetime = field(default_factory=lambda: datetime(2026, 12, 10, 12, 0, 0, tzinfo=timezone.utc))
    step_ms: int = 1000
    auto_advance: bool = True

    def now(self) -> datetime:
        moment = self.current
        if self.auto_advance:
            self.current = self.current + timedelta(milliseconds=self.step_ms)
        return moment

    def advance(self, seconds: float) -> None:
        self.current = self.current + timedelta(seconds=seconds)
