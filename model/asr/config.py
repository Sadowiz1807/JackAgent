"""Pinned local ASR configuration. Inference checkpoint is CTranslate2 (faster-whisper)."""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json


@dataclass(frozen=True)
class ASRConfig:
    model_id: str
    revision: str
    local_path: str
    weights_sha256: str
    device: str = 'cpu'
    compute_type: str = 'int8'
    beam_size: int = 1
    language: str | None = None

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        required = {'model_id', 'revision', 'local_path', 'weights_sha256'}
        if not required <= set(data):
            raise ValueError('missing ASR config fields')
        return cls(**data)

    def resolve_path(self, project_root='.'):
        root = Path(project_root)
        path = Path(self.local_path)
        return path if path.is_absolute() else root / path

    def verify_weights(self, project_root='.'):
        path = self.resolve_path(project_root) / 'model.bin'
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != self.weights_sha256:
            raise ValueError('ASR checkpoint hash mismatch')
        return True
