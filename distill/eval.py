"""Contract-level evaluation for an exported artifact.

This does not claim semantic quality; it measures whether the SM emits the
pinned contract and echoes the snapshot.  A model that fails here is not usable
for the Harness regardless of training loss.
"""
from __future__ import annotations

import json
from pathlib import Path

from contracts.schema import schema_errors
from contracts.serialize import serialize_prompt


def evaluate_records(records, predictor):
    results = []
    for record in records:
        item = {'sample_id': record.get('sample_id'), 'json_ok': False, 'schema_ok': False,
                'echo_ok': False, 'exact_target': False, 'decision_type': None, 'error': None}
        try:
            raw = predictor.predict(serialize_prompt(record['input']))
            item['json_ok'] = isinstance(raw, dict)
            if item['json_ok']:
                errors = schema_errors(raw, 'root-decision-2.0')
                item['schema_ok'] = not errors
                item['schema_errors'] = errors[:5]
                item['echo_ok'] = all(raw.get(key) == record['input'].get(key)
                                      for key in ('request_id', 'task_id', 'task_revision'))
                item['decision_type'] = raw.get('decision', {}).get('type')
                item['exact_target'] = raw == record['target']
        except Exception as exc:  # invalid JSON is a quality failure, not a crash
            item['error'] = f'{type(exc).__name__}: {exc}'
        results.append(item)
    total = len(results)
    return {
        'records': total,
        'json_ok': sum(r['json_ok'] for r in results),
        'schema_ok': sum(r['schema_ok'] for r in results),
        'echo_ok': sum(r['echo_ok'] for r in results),
        'exact_target': sum(r['exact_target'] for r in results),
        'gate_pass': all(r['json_ok'] and r['schema_ok'] and r['echo_ok'] for r in results) if total else False,
        'results': results,
    }


def evaluate_artifact(dataset_path, manifest_path, predictor, *, required_split=None):
    from .exporter import load_exported_artifact
    records, manifest = load_exported_artifact(dataset_path, manifest_path, required_split=required_split)
    report = evaluate_records(records, predictor)
    report['artifact'] = {
        'dataset_sha256': manifest['dataset_sha256'],
        'model_version': manifest.get('model_version'),
        'registry_version': manifest.get('registry_version'),
        'split': required_split,
    }
    return report


def write_report(report, path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
