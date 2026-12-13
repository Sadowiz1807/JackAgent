import pytest
from model.root.train import encode_training_record, train


class TokenizerFixture:
    eos_token_id=99
    def apply_chat_template(self,messages,**kwargs):
        assert kwargs['enable_thinking'] is False
        assert kwargs['add_generation_prompt'] is True
        return 'prompt'
    def encode(self,text,**kwargs):
        assert kwargs['add_special_tokens'] is False
        return [1,2,3] if text=='prompt' else [4,5]


def test_target_only_mask_and_eos():
    record={'prompt':[{'role':'user','content':'input'}],'completion':[{'role':'assistant','content':'{}'}]}
    encoded=encode_training_record(record,TokenizerFixture(),6)
    assert encoded['input_ids']==[1,2,3,4,5,99]
    assert encoded['labels']==[-100,-100,-100,4,5,99]
    assert encoded['attention_mask']==[1]*6
    with pytest.raises(ValueError,match='no silent truncation'):
        encode_training_record(record,TokenizerFixture(),5)


def test_trainer_refuses_empty_or_unaccepted_dataset(tmp_path):
    empty = tmp_path / 'empty.jsonl'
    empty.write_text('', encoding='utf-8')
    with pytest.raises((ValueError, FileNotFoundError)):
        train(config_path='configs/root-qwen3-1.7b.json', dataset_path=empty,
              manifest_path=tmp_path / 'missing.json', output_dir=str(tmp_path / 'checkpoints'),
              run_id='smoke', system_policy='p' * 64, dry_run=True)


def test_train_dry_run_accepts_only_exported_artifact(tmp_path):
    import hashlib
    import json
    from pathlib import Path
    from distill.exporter import export_training_artifact
    snapshot = json.loads(Path('contracts/fixtures/root-step-2.0.json').read_text(encoding='utf-8'))
    target = json.loads(Path('contracts/fixtures/root-decision-finish-2.0.json').read_text(encoding='utf-8'))
    record = {
        'id': 'artifact_sample', 'sample_id': 'artifact_sample', 'kind': 'sample',
        'dataset_version': 'root-sft/2.0', 'scenario_id': 's', 'family_id': 'f',
        'root_id': 'r', 'split_group_id': 'g', 'split': 'train', 'difficulty': 'easy',
        'input': snapshot, 'target': target,
        'completion_source': 'model_finish',
        'review': {'status': 'ACCEPTED', 'reviewer': 'user', 'reviewed_at': '2026-01-01T00:00:00Z'},
        'provenance': {'source': 'workspace_teacher', 'oracle_verified': True,
                       'episode_terminal': True, 'train_eligible': False},
    }
    split_manifest = tmp_path / 'splits.jsonl'
    split_manifest.write_text(json.dumps({'sample_id': 'artifact_sample', 'split': 'train',
        'scenario_id': 's', 'family_id': 'f', 'root_id': 'r', 'split_group_id': 'g'}) + '\n', encoding='utf-8')
    dataset = tmp_path / 'artifact.jsonl'
    manifest_path = tmp_path / 'artifact.manifest.json'
    manifest = export_training_artifact(
        [record], dataset, manifest_path, lambda _: True,
        model_version='sm-test', registry_version='registry-test',
        system_policy_sha256=hashlib.sha256(('p' * 64).encode()).hexdigest(),
        split_manifest=split_manifest,
    )
    assert manifest['gate']['split_manifest_checked'] is True
    result = train(config_path='configs/root-qwen3-1.7b.json', dataset_path=dataset,
                   manifest_path=manifest_path, output_dir=str(tmp_path / 'checkpoints'),
                   run_id='smoke', system_policy='p' * 64, dry_run=True)
    assert result['status'] == 'dry_run' and result['records'] == 1
