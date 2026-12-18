"""Local faster-whisper adapter: audio path -> final transcript, no network."""
from __future__ import annotations
from pathlib import Path
import time
from .config import ASRConfig


class LocalWhisperASR:
    def __init__(self, config: ASRConfig, project_root='.'):
        self.config = config
        self.project_root = Path(project_root)
        path = config.resolve_path(self.project_root)
        if not (path / 'model.bin').is_file():
            raise FileNotFoundError(f'ASR checkpoint missing: {path}')
        config.verify_weights(self.project_root)
        from faster_whisper import WhisperModel
        started = time.monotonic()
        self.model = WhisperModel(str(path), device=config.device, compute_type=config.compute_type,
                                  cpu_threads=8)
        self.load_seconds = time.monotonic() - started

    def transcribe(self, audio_path):
        path = Path(audio_path)
        if not path.is_absolute():
            path = self.project_root / path
        if not path.is_file():
            raise FileNotFoundError(path)
        started = time.monotonic()
        segments, info = self.model.transcribe(str(path), beam_size=self.config.beam_size,
                                               language=self.config.language, vad_filter=False)
        rows = list(segments)
        # Keep the exact text emitted by ASR; normalization belongs to the runtime.
        text = ''.join(segment.text for segment in rows)
        return {
            'text_raw': text,
            'language': info.language,
            'language_probability': getattr(info, 'language_probability', None),
            'audio_duration_s': info.duration,
            'segments': [{'start': seg.start, 'end': seg.end, 'text': seg.text} for seg in rows],
            'decode_seconds': time.monotonic() - started,
            'model_id': self.config.model_id,
            'revision': self.config.revision,
            'weights_sha256': self.config.weights_sha256,
            'device': self.config.device,
            'compute_type': self.config.compute_type,
        }
