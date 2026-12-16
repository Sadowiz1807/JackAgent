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
        train(config_path='configs/root-nemotron-mini-4b.json', dataset_path=empty,
              manifest_path=tmp_path / 'missing.json', output_dir=str(tmp_path / 'checkpoints'),
              run_id='smoke', system_policy='p' * 64, dry_run=True)


def test_train_dry_run_accepts_dev_artifact(tmp_path):
    import hashlib
    import json
    from pathlib import Path
    from distill.exporter import export_training_artifact
    snapshot = json.loads(Path('contracts/fixtures/root-step-2.0.json').read_text(encoding='utf-8'))
    target = json.loads(Path('contracts/fixtures/root-decision-finish-2.0.json').read_text(encoding='utf-8'))
    base = {
        'id': 'd', 'sample_id': 'd', 'kind': 'sample', 'dataset_version': 'root-sft/2.0',
        'scenario_id': 'dev', 'family_id': 'dev', 'root_id': 'dev', 'split_group_id': 'dev',
        'difficulty': 'easy', 'input': snapshot, 'target': target,
        'review': {'status': 'ACCEPTED', 'reviewer': 'Sadowiz', 'reviewed_at': '2026-01-01T00:00:00Z'},
        'provenance': {'source': 'workspace_teacher', 'oracle_verified': True,
                       'episode_terminal': True, 'train_eligible': False},
    }
    train_record = dict(base, split='train', sample_id='t', id='t', scenario_id='train',
                        family_id='train', root_id='train', split_group_id='train')
    dev_record = dict(base, split='dev')
    split = tmp_path / 'splits.jsonl'
    split.write_text(''.join(json.dumps({'sample_id': r['sample_id'], 'split': r['split'],
        'scenario_id': r['scenario_id'], 'family_id': r['family_id'], 'root_id': r['root_id'],
        'split_group_id': r['split_group_id']}) + '\n' for r in (train_record, dev_record)), encoding='utf-8')
    train_ds, train_manifest = tmp_path / 'train.jsonl', tmp_path / 'train.manifest.json'
    dev_ds, dev_manifest = tmp_path / 'dev.jsonl', tmp_path / 'dev.manifest.json'
    policy = hashlib.sha256(('p' * 64).encode()).hexdigest()
    export_training_artifact([train_record], train_ds, train_manifest, lambda _: True,
                             model_version='sm', registry_version='reg', system_policy_sha256=policy,
                             split_manifest=split)
    export_training_artifact([dev_record], dev_ds, dev_manifest, lambda _: True,
                             model_version='sm', registry_version='reg', system_policy_sha256=policy,
                             split_manifest=split, required_split='dev')
    result = train(config_path='configs/root-nemotron-mini-4b.json', dataset_path=train_ds,
                   manifest_path=train_manifest, dev_dataset=dev_ds, dev_manifest=dev_manifest,
                   output_dir=str(tmp_path / 'checkpoints'), run_id='devcheck',
                   system_policy='p' * 64, dry_run=True)
    assert result['dev_records'] == 1 and result['status'] == 'dry_run'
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
    result = train(config_path='configs/root-nemotron-mini-4b.json', dataset_path=dataset,
                   manifest_path=manifest_path, output_dir=str(tmp_path / 'checkpoints'),
                   run_id='smoke', system_policy='p' * 64, dry_run=True)
    assert result['status'] == 'dry_run' and result['records'] == 1
