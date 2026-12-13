import copy
import json
from pathlib import Path
import pytest
from distill.config import RunConfig, FEATURES
from distill.scenarios import Scenario
from distill.splits import validate_splits
from distill.dataset import training_record
from distill.mock_teacher import MockTeacher


def scenario(status='ACCEPTED'):
    snapshot=json.loads(Path('contracts/fixtures/root-step-2.0.json').read_text(encoding='utf-8'))
    return {'scenario_id':'s','version':1,'family_id':'f','source_group_id':'g',
            'public_snapshot':snapshot,'private_user':{'answer':'PRIVATE_USER_SENTINEL'},
            'oracle':{'expected':'ORACLE_SENTINEL'},
            'review':{'status':status,'reviewer':'test-human','reviewed_at':'2026-01-01T00:00:00Z'}}


def test_projection_copies_without_private_oracle():
    value=Scenario(scenario())
    public=value.agent_context()
    assert 'SENTINEL' not in json.dumps(public)
    public['snapshot']['task']['goal']='changed'
    assert value.agent_context()['snapshot']['task']['goal']!='changed'
    user=value.user_context('question',[])
    assert 'PRIVATE_USER_SENTINEL' in json.dumps(user)
    assert 'ORACLE_SENTINEL' not in json.dumps(user)


def test_scenario_review_gate():
    with pytest.raises(ValueError):Scenario(scenario('PENDING')).agent_context()
    record=scenario();record['unexpected']='hidden'
    with pytest.raises(ValueError):Scenario(record)


def test_family_leakage_rejected():
    a={'sample_id':'a','scenario_id':'s1','family_id':'f','root_id':'r1','split_group_id':'g1','split':'train'}
    b={**a,'sample_id':'b','scenario_id':'s2','split_group_id':'g2','root_id':'r2','split':'test'}
    with pytest.raises(ValueError):validate_splits([a,b])
    b['split']='train';assert validate_splits([a,b])


def test_training_text_does_not_include_audit():
    sample={'input':scenario()['public_snapshot'],'target':{'schema_version':'root-decision/2.0'},
            'evaluation':{'secret':'ORACLE_SENTINEL'},'original_request':'CLEAN_SENTINEL'}
    result=training_record(sample,'policy')
    assert 'SENTINEL' not in json.dumps(result)


def test_mock_no_missing_response_fallback():
    teacher=MockTeacher({('label','r'):{'ok':True}})
    req={'role':'label','request_id':'r','request_hash':'hash'}
    assert teacher.respond(req)['output']=={'ok':True}
    with pytest.raises(ValueError):teacher.respond({**req,'role':'user'})


def test_real_run_stays_locked_even_if_config_is_present():
    cfg=RunConfig('r',mock=False,teacher_workspace='data/teacher',approved=True,
                  score_weights={k:1 for k in FEATURES},score_policy_version='test')
    with pytest.raises(ValueError,match='locked by user'):cfg.validate()
