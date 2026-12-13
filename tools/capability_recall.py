"""Evaluate capability retrieval recall on a fixed JSONL case file.

Usage:
  python tools/capability_recall.py --project-root . --cases data/retrieval_cases.jsonl --top-k 12
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from runtime.registry import Registry
from runtime.retrieval import recall_at_k


def main(argv=None):
    parser = argparse.ArgumentParser(description='BM25/embedding capability recall@k')
    parser.add_argument('--project-root', default='.')
    parser.add_argument('--cases', required=True)
    parser.add_argument('--top-k', type=int, default=12)
    parser.add_argument('--min-recall', type=float, default=1.0)
    parser.add_argument('--embedding-config')
    args = parser.parse_args(argv)
    registry = Registry.build(args.project_root)
    cases = [json.loads(line) for line in Path(args.cases).read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    embedding = None
    if args.embedding_config:
        from model.embedding import EmbeddingConfig, LocalEmbedder
        embedding = LocalEmbedder(EmbeddingConfig.load(args.embedding_config), args.project_root)
    report = recall_at_k(registry.resources.capabilities, cases, top_k=args.top_k,
                         embedding=embedding, texts=registry.capability_texts())
    report['embedding'] = args.embedding_config
    report['min_recall'] = args.min_recall
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report['recall'] < args.min_recall:
        raise SystemExit(1)
    return report


if __name__ == '__main__':
    main()
