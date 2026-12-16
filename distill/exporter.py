"""Single export gate for training artifacts.

A trainer must consume the dataset + manifest produced here, not an arbitrary
JSONL.  The manifest binds the exact bytes, record hashes, split and gate
evidence so the trainer cannot be bypassed by editing one boolean.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .dataset import validate_candidates
from .review import digest
from .splits import validate_splits
from contracts.split_integrity import bind_records, inventory_hash

EXPORT_FORMAT = 'root-sft-artifact/1.0'
EXPORTER_VERSION = '1.0.0'


def sha256_file(path):
    hasher = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            hasher.update(chunk)
    return hasher.hexdigest()


def export_training_artifact(
    records,
    dataset_path,
    manifest_path,
    independent_check,
    *,
    model_version,
    registry_version,
    system_policy_sha256,
    split_manifest=None,
    required_split='train',
):
    if required_split not in {'train', 'dev', 'test'}:
        raise ValueError('invalid artifact split')
    if not model_version or not registry_version:
        raise ValueError('explicit model_version and registry_version required')
    if not system_policy_sha256:
        raise ValueError('system policy hash required')
    for path in (dataset_path, manifest_path):
        if Path(path).exists():
            raise FileExistsError(f'export target exists: {path}')
    if split_manifest is None:
        raise ValueError('complete split inventory required')
    split_records = [json.loads(line) for line in Path(split_manifest).read_text(encoding='utf-8').splitlines() if line.strip()]
    records = list(records)
    bind_records(records, split_records)
    validated = validate_candidates(records, independent_check, required_split=required_split)
    dataset = Path(dataset_path)
    dataset.parent.mkdir(parents=True, exist_ok=True)
    with dataset.open('x', encoding='utf-8') as stream:
        for record in validated:
            stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + '\n')
    entries = []
    for record in validated:
        entries.append({
            'sample_id': record['sample_id'],
            'record_sha256': digest(record),
            'split': record['split'],
            'scenario_id': record['scenario_id'],
            'family_id': record['family_id'],
            'root_id': record['root_id'],
            'split_group_id': record['split_group_id'],
        })
    manifest = {
        'format': EXPORT_FORMAT,
        'exporter_version': EXPORTER_VERSION,
        'created_at': datetime.now(timezone.utc).isoformat(),
        'dataset_path': str(dataset_path),
        'dataset_sha256': sha256_file(dataset),
        'record_count': len(validated),
        'split': required_split,
        'records': entries,
        'split_inventory': split_records,
        'split_inventory_sha256': inventory_hash(split_records),
        'gate': {
            'all_split_train': required_split == 'train',
            'no_mock_source': True,
            'oracle_verified': True,
            'episode_terminal': True,
            'independent_check': True,
            'split_manifest_checked': split_manifest is not None,
        },
        'model_version': model_version,
        'registry_version': registry_version,
        'system_policy_sha256': system_policy_sha256,
    }
    Path(manifest_path).parent.mkdir(parents=True, exist_ok=True)
    Path(manifest_path).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return manifest


def load_exported_artifact(dataset_path, manifest_path, *, required_split=None):
    """Read-only verification used by evaluation; never mutates the artifact."""
    manifest = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    if manifest.get('format') != EXPORT_FORMAT:
        raise ValueError('unsupported artifact format')
    if manifest.get('dataset_sha256') != sha256_file(dataset_path):
        raise ValueError('artifact dataset hash mismatch')
    entries = manifest.get('records') or []
    records = [json.loads(line) for line in Path(dataset_path).read_text(encoding='utf-8').splitlines() if line.strip()]
    if len(records) != manifest.get('record_count') or len(entries) != len(records):
        raise ValueError('artifact record count mismatch')
    for record, entry in zip(records, entries):
        if entry.get('sample_id') != record.get('sample_id') or entry.get('record_sha256') != digest(record):
            raise ValueError('artifact record hash mismatch')
        if required_split is not None and record.get('split') != required_split:
            raise ValueError(f'artifact split must be {required_split}')
    return records, manifest
