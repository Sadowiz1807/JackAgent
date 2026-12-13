import json
from pathlib import Path
import pytest
from distill.teacher import WorkspaceTeacher


def request(teacher):
    snapshot=json.loads(Path('contracts/fixtures/root-step-2.0.json').read_text(encoding='utf-8'))
    return teacher.submit('req_1','scenario_1','label',{'snapshot':snapshot},context_policy='public_only_fresh_session')


def respond(tmp_path, req, **updates):
    response={'format':'teacher-response/1.0','request_id':req['request_id'],
              'request_hash':req['request_hash'],'role':req['role'],'status':'completed',
              'output':{'decision':'placeholder'},'teacher':{'agent':'deepseek-harness','session_id':'session-1','context_isolated':True}}
    response.update(updates)
    (tmp_path/'responses/req_1.jsonl').write_text(json.dumps(response)+'\n')


def test_pending_resume_and_no_auto_review(tmp_path):
    teacher=WorkspaceTeacher(tmp_path);req=request(teacher)
    assert teacher.receive('req_1',lambda *_:True) is None
    respond(tmp_path,req)
    receipt=teacher.receive('req_1',lambda *_:True)
    assert receipt['review_status']=='PENDING'
    assert WorkspaceTeacher(tmp_path).receive('req_1',lambda *_:True)==receipt
    respond(tmp_path,req,output={'changed':True})
    with pytest.raises(ValueError,match='changed'):teacher.receive('req_1',lambda *_:True)


@pytest.mark.parametrize('updates',[{'role':'user'},{'request_hash':'wrong'},{'request_id':'other'}])
def test_stale_wrong_role_rejected(tmp_path,updates):
    teacher=WorkspaceTeacher(tmp_path);req=request(teacher);respond(tmp_path,req,**updates)
    with pytest.raises(ValueError):teacher.receive('req_1',lambda *_:True)


def test_validator_and_private_context_gate(tmp_path):
    teacher=WorkspaceTeacher(tmp_path);req=request(teacher);respond(tmp_path,req)
    with pytest.raises(ValueError,match='validation'):teacher.receive('req_1',lambda *_:False)
    respond(tmp_path,req,teacher={'agent':'deepseek-harness','session_id':'s','context_isolated':False})
    with pytest.raises(ValueError,match='quarantine'):teacher.receive('req_1',lambda *_:True)
    with pytest.raises(ValueError):teacher.submit('../escape','s','user',{},context_policy='user_private')
    with pytest.raises(ValueError):teacher.submit('r','s','label',{'snapshot':{},'private':{}},context_policy='public_only_fresh_session')
