"""Tóm tắt trích xuất local; không gọi model hoặc endpoint."""
import re
from collections import Counter
from resources._support import success


def run(arguments, context):
    sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+|\n+', arguments['text']) if s.strip()]
    count = arguments.get('sentences', 3)
    tokens = [re.findall(r'\w+', s.casefold()) for s in sentences]
    frequency = Counter(w for row in tokens for w in set(row) if len(w) > 2)
    ranked = sorted(range(len(sentences)), key=lambda i: (-sum(frequency[w] for w in tokens[i]) / max(len(tokens[i]), 1), i))
    selected = sorted(ranked[:count])
    return success({'summary': ' '.join(sentences[i] for i in selected), 'method': 'extractive', 'source_sentence_indices': selected})
