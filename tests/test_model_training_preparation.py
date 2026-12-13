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


def test_trainer_not_silently_successful():
    with pytest.raises(NotImplementedError):train()
