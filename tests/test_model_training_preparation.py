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
    with pytest.raises(ValueError, match='empty'):
        train(config_path='configs/root-qwen3-1.7b.json', dataset_path=empty,
              output_dir=str(tmp_path / 'checkpoints'), run_id='smoke',
              system_policy='p' * 64, dry_run=True)


def test_train_dry_run_accepts_only_reviewed_train_eligible_record(tmp_path):
    import json
    from pathlib import Path
    snapshot = json.loads(Path('contracts/fixtures/root-step-2.0.json').read_text(encoding='utf-8'))
    target = json.loads(Path('contracts/fixtures/root-decision-finish-2.0.json').read_text(encoding='utf-8'))
    record = {
        'dataset_version': 'root-sft/2.0',
        'input': snapshot,
        'target': target,
        'review': {'status': 'ACCEPTED', 'reviewer': 'user', 'reviewed_at': '2026-01-01T00:00:00Z'},
        'provenance': {'train_eligible': True, 'source': 'test_fixture'},
    }
    path = tmp_path / 'accepted.jsonl'
    path.write_text(json.dumps(record, ensure_ascii=False) + '\n', encoding='utf-8')
    manifest = train(config_path='configs/root-qwen3-1.7b.json', dataset_path=path,
                     output_dir=str(tmp_path / 'checkpoints'), run_id='smoke',
                     system_policy='p' * 64, dry_run=True)
    assert manifest['status'] == 'dry_run' and manifest['records'] == 1
