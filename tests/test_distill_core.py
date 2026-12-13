import json
import pytest
from distill.config import RunConfig, FEATURES
from distill.budget import BudgetLedger
from distill.branches import BranchCoordinator
from distill.review import export_records, import_records


def test_real_config_fail_closed():
    with pytest.raises(ValueError):RunConfig('run', mock=False).validate()
    assert RunConfig('mock').validate().mock


def test_budget_timeout_and_retry_cost():
    ledger=BudgetLedger(100,'1')
    ledger.reserve('r1','s','agent',70,'0.7')
    with pytest.raises(ValueError):ledger.reserve('r2','s','user',40,'0.1')
    ledger.settle('r1',50,'0.5')
    ledger.reserve('r2','s','label',40,'0.4')
    with pytest.raises(ValueError):ledger.reserve('r2','s','label',1,'0')
    with pytest.raises(ValueError):ledger.settle('r2',41,'0.4')
    assert ledger.reservations['r2'].tokens==40


def test_branch_clone_horizon_and_no_recursion():
    weights={k:1 for k in FEATURES};vector={k:0 for k in FEATURES}
    manager=BranchCoordinator(weights);snap={'snapshot_id':'snap_a','facts':[]};state={'value':0}
    b=manager.fork('s',snap,state,vector)
    b.checkpoint['value']=10
    assert state['value']==0
    assert manager.fork('s',snap,state,vector) is b
    with pytest.raises(ValueError):manager.fork('s',snap,state,vector,origin='teacher')
    for horizon in (3,6,9):
        for _ in range(3):manager.record_decision(b,tokens=2)
        assert b.decisions==horizon
        manager.evaluate_horizon(b,progress=True,feasible=True,evidence=['obs'],vector=vector)
    assert b.status=='horizon_exhausted'


def test_score_tie_prefers_low_tokens():
    manager=BranchCoordinator({k:1 for k in FEATURES});vector={k:0 for k in FEATURES}
    a=manager.fork('s',{'snapshot_id':'a'},{},vector)
    b=manager.fork('s',{'snapshot_id':'b'},{},vector)
    a.tokens=10
    assert manager.next() is b


def test_review_never_auto_accepts_and_revalidates(tmp_path):
    record={'id':'one','kind':'sample','input':{'public':True},'target':{'x':1}}
    path=tmp_path/'review.jsonl';export_records([record],path)
    assert import_records(path,{'one':record},'user',lambda _:True)==([],[])
    item=json.loads(path.read_text());item['review']['status']='ACCEPTED';item['record']['target']={'x':2}
    path.write_text(json.dumps(item)+'\n')
    with pytest.raises(ValueError):import_records(path,{'one':record},'user',lambda _:False)
    result,audit=import_records(path,{'one':record},'user',lambda _:True)
    assert result[0]['target']=={'x':2} and audit
    item['record']['input']={'private':True};path.write_text(json.dumps(item)+'\n')
    with pytest.raises(ValueError):import_records(path,{'one':record},'user',lambda _:True)
