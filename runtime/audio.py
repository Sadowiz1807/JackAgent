"""Audio frontend boundary (ARCHITECTURE §4).

MVP ships a push-to-talk friendly adapter surface; concrete ASR/TTS engines are
still open decisions (ARCHITECTURE §1.3), so this module contains no vendor
code and no hard-coded sample rate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

__all__ = ["Utterance", "AudioFrontend", "NullAudioFrontend"]


@dataclass
class Utterance:
    utterance_id: str
    pcm: bytes
    sample_rate: int
    channels: int
    started_at: str
    ended_at: str
    metadata: dict[str, Any] = field(default_factory=dict)


class AudioFrontend:
    """Adapter protocol: capture → VAD/endpointing → final utterance."""

    def capture(self) -> None:  # pragma: no cover - protocol
        raise NotImplementedError

    def utterances(self) -> Iterable[Utterance]:  # pragma: no cover - protocol
        raise NotImplementedError

    def on_partial(self, callback: Callable[[str], None]) -> None:  # pragma: no cover - protocol
        self._partial = callback


class NullAudioFrontend(AudioFrontend):
    """No-microphone frontend used by text tests and headless runs."""

    def __init__(self) -> None:
        self._utterances: list[Utterance] = []
        self.recording = False

    def capture(self) -> None:
        self.recording = True

    def stop(self) -> None:
        self.recording = False

    def push(self, utterance: Utterance) -> None:
        self._utterances.append(utterance)

    def utterances(self) -> Iterable[Utterance]:
        items, self._utterances = self._utterances, []
        return items
