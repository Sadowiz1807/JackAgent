"""Small, independent embedding encoder for capability retrieval.

This model is intentionally separate from the decision model.  Swapping the
decision model must not change the capability index; swapping this model
requires rebuilding tool vectors and re-running recall@k.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class EmbeddingConfig:
    model_id: str
    revision: str
    local_path: str
    dimensions: int
    max_length: int = 512
    batch_size: int = 16
    device: str = 'auto'
    dtype: str = 'bfloat16'
    query_instruction: str = 'Given a user request, retrieve the most relevant tool'
    document_instruction: str = ''

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        for key in ('model_id', 'revision', 'local_path', 'dimensions'):
            if not data.get(key):
                raise ValueError(f'{key} required')
        if data['dimensions'] not in {384, 512, 768, 1024, 1536, 2048, 2560, 4096}:
            raise ValueError('unsupported embedding dimension')
        return cls(**data)


class LocalEmbedder:
    """Last-token, L2-normalized encoder used only for capability search."""

    def __init__(self, config: EmbeddingConfig, project_root='.'):
        self.config = config
        self.project_root = Path(project_root)
        self._lock = threading.Lock()
        self._cache: dict[tuple[bool, str], np.ndarray] = {}
        self._tokenizer = None
        self._model = None
        self._device = None

    def _resolve_path(self) -> Path:
        path = Path(self.config.local_path)
        return path if path.is_absolute() else self.project_root / path

    def _load(self):
        if self._model is not None:
            return
        import torch
        from transformers import AutoModel, AutoTokenizer
        path = self._resolve_path()
        if not path.exists():
            raise FileNotFoundError(f'embedding model path missing: {path}')
        self._tokenizer = AutoTokenizer.from_pretrained(
            path, local_files_only=True, trust_remote_code=False)
        if self._tokenizer.pad_token_id is None:
            self._tokenizer.pad_token = self._tokenizer.eos_token
        if self.config.device == 'auto':
            device = 'cuda' if torch.cuda.is_available() else 'cpu'
        else:
            device = self.config.device
        dtype = torch.bfloat16 if device == 'cuda' and self.config.dtype == 'bfloat16' else (
            torch.float16 if device == 'cuda' and self.config.dtype == 'float16' else torch.float32)
        model = AutoModel.from_pretrained(
            path, local_files_only=True, trust_remote_code=False,
            torch_dtype=dtype, attn_implementation='sdpa')
        model.to(device)
        model.eval()
        self._model = model
        self._device = device

    def _text(self, text: str, query: bool) -> str:
        prefix = self.config.query_instruction if query else self.config.document_instruction
        return f'{prefix}\nQuery: {text}' if query and prefix else text

    def embed(self, texts, *, query: bool = False) -> np.ndarray:
        if isinstance(texts, str):
            texts = [texts]
        texts = [str(text) for text in texts]
        with self._lock:
            self._load()
            import torch
            missing = [(index, self._text(text, query)) for index, text in enumerate(texts)
                       if (query, text) not in self._cache]
            if missing:
                for start in range(0, len(missing), self.config.batch_size):
                    batch = missing[start:start + self.config.batch_size]
                    encoded = self._tokenizer([value for _index, value in batch],
                                              padding=True, truncation=True,
                                              max_length=self.config.max_length,
                                              return_tensors='pt')
                    encoded = {key: value.to(self._device) for key, value in encoded.items()}
                    with torch.inference_mode():
                        hidden = self._model(**encoded).last_hidden_state
                    lengths = encoded['attention_mask'].sum(dim=1) - 1
                    vectors = hidden[torch.arange(hidden.shape[0], device=hidden.device), lengths]
                    vectors = torch.nn.functional.normalize(vectors.float(), p=2, dim=1)
                    vectors = vectors.cpu().numpy()
                    for (index, _value), vector in zip(batch, vectors):
                        self._cache[(query, texts[index])] = vector
            return np.stack([self._cache[(query, text)] for text in texts])

    def embed_one(self, text: str, *, query: bool = False) -> list[float]:
        return self.embed([text], query=query)[0].tolist()

    def __call__(self, text: str) -> list[float]:
        return self.embed_one(text, query=False)

    def close(self):
        self._model = None
        self._tokenizer = None
        self._cache.clear()
