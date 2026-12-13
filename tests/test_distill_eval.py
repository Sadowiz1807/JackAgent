import hashlib
import json
from pathlib import Path

from distill.eval import evaluate_artifact, evaluate_records
from distill.exporter import export_training_artifact


def _artifact(tmp_path):
    snapshot = json.loads(Path('contracts/fixtures/root-step-2.0.json').read_text(encoding='utf-8'))
    target = json.loads(Path('contracts/fixtures/root-decision-finish-2.0.json').read_text(encoding='utf-8'))
    record = {
        'id': 'e', 'sample_id': 'e', 'kind': 'sample', 'dataset_version': 'root-sft/2.0',
        'scenario_id': 's', 'family_id': 'f', 'root_id': 'r', 'split_group_id': 'g',
        'split': 'train', 'difficulty': 'easy', 'input': snapshot, 'target': target,
        'review': {'status': 'ACCEPTED', 'reviewer': 'Sadowiz', 'reviewed_at': '2026-01-01T00:00:00Z'},
        'provenance': {'source': 'workspace_teacher', 'oracle_verified': True,
                       'episode_terminal': True, 'train_eligible': False},
    }
    split = tmp_path / 'split.jsonl'
    split.write_text(json.dumps({'sample_id': 'e', 'split': 'train', 'scenario_id': 's',
                                 'family_id': 'f', 'root_id': 'r', 'split_group_id': 'g'}) + '\n', encoding='utf-8')
    dataset = tmp_path / 'd.jsonl'
    manifest = tmp_path / 'd.manifest.json'
    export_training_artifact([record], dataset, manifest, lambda _: True,
                             model_version='sm', registry_version='reg',
                             system_policy_sha256=hashlib.sha256(b'p' * 64).hexdigest(),
                             split_manifest=split)
    return dataset, manifest, target


class TargetPredictor:
    def __init__(self, target):
        self.target = target

    def predict(self, prompt):
        return self.target


def test_eval_pass_and_contract_failure(tmp_path):
    dataset, manifest, target = _artifact(tmp_path)
    assert evaluate_artifact(dataset, manifest, TargetPredictor(target))['gate_pass'] is True
    broken = dict(target)
    del broken['schema_version']
    report = evaluate_artifact(dataset, manifest, TargetPredictor(broken))
    assert report['json_ok'] == 1 and report['schema_ok'] == 0 and report['gate_pass'] is False


def test_eval_catches_invalid_json(tmp_path):
    dataset, manifest, target = _artifact(tmp_path)
    class Broken:
        def predict(self, prompt):
            raise ValueError('unterminated JSON')
    report = evaluate_artifact(dataset, manifest, Broken())
    assert report['results'][0]['error'].startswith('ValueError') and report['gate_pass'] is False
