"""Deterministic capability discovery for large tool catalogs.

BM25 is the default because it is local, deterministic and needs no model.  An
embedding scorer can be supplied by the caller, but the Harness never downloads
or calls an embedding service.  Retrieval only selects candidates for the
prompt; the full registry remains the authorization/validation source.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from typing import Callable, Iterable, Mapping

from contracts.text import normalize_text

_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize('NFD', normalize_text(text or ''))
    without_marks = ''.join(char for char in decomposed if unicodedata.category(char) != 'Mn')
    return without_marks.replace('đ', 'd').replace('Đ', 'D')


def tokenize(text: str) -> list[str]:
    # Fold diacritics so "am luong" can retrieve "âm lượng" while preserving
    # underscores as word separators. A light plural fold helps tool names such
    # as files.search match "file".
    tokens = _TOKEN.findall(_fold(text))
    return [token[:-1] if len(token) > 4 and token.endswith('s') and not token.endswith('ss') else token
            for token in tokens]


def _schema_text(value, depth=0) -> list[str]:
    if depth > 3:
        return []
    parts: list[str] = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key in {'properties', 'required', 'enum', 'description', 'title', 'type'}:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, list):
                    parts.extend(str(x) for x in item if isinstance(x, (str, int)))
            parts.extend(_schema_text(item, depth + 1))
    elif isinstance(value, list):
        for item in value:
            parts.extend(_schema_text(item, depth + 1))
    return parts


def capability_text(capability: Mapping) -> str:
    return " ".join([
        str(capability.get('name', '')).replace('.', ' '),
        str(capability.get('description', '')),
        " ".join(_schema_text(capability.get('input_schema', {}))),
        " ".join(_schema_text(capability.get('output_schema', {}))),
    ])


class Bm25Index:
    def __init__(self, documents: Mapping[str, str], *, k1: float = 1.2, b: float = 0.75):
        self.names = sorted(documents)
        self.tokens = {name: tokenize(documents[name]) for name in self.names}
        self.lengths = {name: len(tokens) for name, tokens in self.tokens.items()}
        self.avg_length = sum(self.lengths.values()) / len(self.lengths) if self.lengths else 0.0
        self.k1, self.b = k1, b
        self.doc_freq = Counter()
        for tokens in self.tokens.values():
            self.doc_freq.update(set(tokens))

    def search(self, query: str, *, top_k: int) -> list[tuple[str, float]]:
        terms = list(dict.fromkeys(tokenize(query)))
        if not terms:
            return [(name, 0.0) for name in self.names[:top_k]]
        count = len(self.names)
        scored = []
        for name in self.names:
            tokens = self.tokens[name]
            frequencies = Counter(tokens)
            length = self.lengths[name]
            score = 0.0
            for term in terms:
                frequency = frequencies.get(term, 0)
                if not frequency:
                    continue
                df = self.doc_freq.get(term, 0)
                idf = math.log(1.0 + (count - df + 0.5) / (df + 0.5))
                denominator = frequency + self.k1 * (1.0 - self.b + self.b * length / (self.avg_length or 1.0))
                score += idf * frequency * (self.k1 + 1.0) / denominator
            scored.append((name, score))
        scored.sort(key=lambda item: (-item[1], item[0]))
        return scored[:top_k]


def rank_capabilities(
    capabilities: Mapping[str, Mapping],
    query: str,
    *,
    top_k: int,
    required: Iterable[str] = (),
    embedding: Callable[[str], list[float]] | None = None,
    texts: Mapping[str, str] | None = None,
) -> list[str]:
    if type(top_k) is not int or top_k <= 0:
        raise ValueError('positive capability top_k required')
    required_names = [name for name in dict.fromkeys(required) if name in capabilities]
    documents = {name: (texts or {}).get(name) or capability_text(capability)
                 for name, capability in capabilities.items()}
    if embedding is not None:
        names = list(documents)
        if hasattr(embedding, 'embed'):
            query_vector = list(embedding.embed([query], query=True)[0])
            vectors = [list(vector) for vector in embedding.embed([documents[name] for name in names], query=False)]
        elif hasattr(embedding, 'encode'):
            query_vector = list(embedding.encode(query))
            vectors = [list(vector) for vector in embedding.encode([documents[name] for name in names])]
        else:
            query_vector = list(embedding(query))
            vectors = [list(embedding(text)) for text in documents.values()]

        def cosine(vector):
            dot = sum(a * b for a, b in zip(query_vector, vector))
            norm = math.sqrt(sum(a * a for a in query_vector)) * math.sqrt(sum(b * b for b in vector))
            return dot / norm if norm else 0.0

        ranked = sorted(((name, cosine(vector)) for name, vector in zip(names, vectors)),
                        key=lambda item: (-item[1], item[0]))[:top_k]
    else:
        ranked = Bm25Index(documents).search(query, top_k=top_k)
    selected = list(required_names)
    for name, _score in ranked:
        if name not in selected:
            selected.append(name)
        if len(selected) >= max(top_k, len(required_names)):
            break
    return selected


def recall_at_k(capabilities: Mapping[str, Mapping], cases: Iterable[Mapping], *, top_k: int,
               embedding: Callable[[str], list[float]] | None = None,
               texts: Mapping[str, str] | None = None) -> dict:
    """Deterministic retrieval regression metric for a fixed case file."""
    failures = []
    hits = 0
    total_expected = 0
    case_count = 0
    for case in cases:
        query = case.get('query')
        expected = case.get('expected') or []
        if not isinstance(query, str) or not isinstance(expected, list) or not expected:
            raise ValueError('case requires query and non-empty expected list')
        unknown = [name for name in expected if name not in capabilities]
        if unknown:
            raise ValueError(f'case expects unknown capabilities: {unknown}')
        selected = rank_capabilities(capabilities, query, top_k=top_k, embedding=embedding, texts=texts)
        found = [name for name in expected if name in selected]
        hits += len(found)
        total_expected += len(expected)
        case_count += 1
        if len(found) != len(expected):
            failures.append({'query': query, 'expected': expected, 'selected': selected,
                             'missing': [name for name in expected if name not in selected]})
    return {
        'cases': case_count,
        'top_k': top_k,
        'expected_total': total_expected,
        'hits': hits,
        'recall': (hits / total_expected) if total_expected else 0.0,
        'failures': failures,
    }
