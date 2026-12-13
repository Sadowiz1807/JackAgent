import hashlib
import json
from pathlib import Path

import pytest

from contracts.schema import validate_schema
from distill.dataset import validate_candidates
from distill.exporter import export_training_artifact
from model.root.train import load_training_artifact


def record(split='train', source='workspace_teacher'):
    snapshot = json.loads(Path('contracts/fixtures/root-step-2.0.json').read_text(encoding='utf-8'))
    target = json.loads(Path('contracts/fixtures/root-decision-finish-2.0.json').read_text(encoding='utf-8'))
    return {
        'id': 's', 'sample_id': 's', 'kind': 'sample', 'dataset_version': 'root-sft/2.0',
        'scenario_id': 'sc', 'family_id': 'f', 'root_id': 'r', 'split_group_id': 'g',
        'split': split, 'difficulty': 'easy', 'input': snapshot, 'target': target,
        'completion_source': 'model_finish',
        'review': {'status': 'ACCEPTED', 'reviewer': 'Sadowiz', 'reviewed_at': '2026-01-01T00:00:00Z'},
        'provenance': {'source': source, 'oracle_verified': True, 'episode_terminal': True,
                       'train_eligible': False},
    }


def test_export_rejects_test_split():
    with pytest.raises(ValueError, match='split'):
        validate_candidates([record(split='test')], lambda _: True)


def test_export_rejects_mock_source():
    with pytest.raises(ValueError, match='mock'):
        validate_candidates([record(source='mock_fixture')], lambda _: True)


def test_export_rejects_invalid_review_timestamp():
    value = record()
    value['review']['reviewed_at'] = 'not-a-date'
    with pytest.raises(ValueError, match='ISO-8601'):
        validate_candidates([value], lambda _: True)


def test_export_rejects_missing_oracle_or_terminal():
    value = record()
    value['provenance']['oracle_verified'] = False
    with pytest.raises(ValueError, match='oracle'):
        validate_candidates([value], lambda _: True)
    value = record()
    value['provenance']['episode_terminal'] = False
    with pytest.raises(ValueError, match='terminal'):
        validate_candidates([value], lambda _: True)


def test_exported_artifact_binds_hash_and_split_gate(tmp_path):
    split = tmp_path / 'splits.jsonl'
    split.write_text(json.dumps({'sample_id': 's', 'split': 'train', 'scenario_id': 'sc',
                                 'family_id': 'f', 'root_id': 'r', 'split_group_id': 'g'}) + '\n', encoding='utf-8')
    dataset = tmp_path / 'dataset.jsonl'
    manifest_path = tmp_path / 'manifest.json'
    manifest = export_training_artifact(
        [record()], dataset, manifest_path, lambda _: True,
        model_version='sm-test', registry_version='reg-test',
        system_policy_sha256=hashlib.sha256(b'policy').hexdigest(), split_manifest=split,
    )
    assert manifest['gate']['split_manifest_checked'] is True
    loaded, loaded_manifest = load_training_artifact(dataset, manifest_path)
    assert len(loaded) == 1 and loaded_manifest['dataset_sha256'] == manifest['dataset_sha256']


def test_trainer_rejects_tampered_dataset(tmp_path):
    split = tmp_path / 'splits.jsonl'
    split.write_text(json.dumps({'sample_id': 's', 'split': 'train', 'scenario_id': 'sc',
                                 'family_id': 'f', 'root_id': 'r', 'split_group_id': 'g'}) + '\n', encoding='utf-8')
    dataset = tmp_path / 'dataset.jsonl'
    manifest_path = tmp_path / 'manifest.json'
    export_training_artifact([record()], dataset, manifest_path, lambda _: True,
                             model_version='sm-test', registry_version='reg-test',
                             system_policy_sha256=hashlib.sha256(b'policy').hexdigest(), split_manifest=split)
    dataset.write_text(dataset.read_text(encoding='utf-8') + '\n', encoding='utf-8')
    with pytest.raises(ValueError, match='hash'):
        load_training_artifact(dataset, manifest_path)
