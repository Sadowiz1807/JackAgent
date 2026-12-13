import copy
import json
import pytest
from distill.runner import run_mock_pilot, run_teacher_pilot, collect_teacher_pilot
from distill.oracle import check_read_state
from distill.simulator import ReadStateSimulator


def test_mock_pilot_produces_review_pending(tmp_path):
    output=tmp_path/'pilot'
    result=run_mock_pilot(output)
    assert result['terminal_verified'] and not result['student_executed']
    records=[json.loads(line) for line in (output/'review.jsonl').read_text(encoding='utf-8').splitlines()]
    assert len(records)==2
    assert all(r['review']['status']=='PENDING' for r in records)
    assert all(r['record']['provenance']['train_eligible'] is False for r in records)
    assert len(list((output/'teacher'/'accepted').glob('*.jsonl')))==2
    with pytest.raises(FileExistsError):run_mock_pilot(output)


def test_oracle_wrong_result_rejected(tmp_path):
    run_mock_pilot(tmp_path/'pilot')
    records=[json.loads(line)['record'] for line in (tmp_path/'pilot/review.jsonl').read_text(encoding='utf-8').splitlines()]
    sample=records[-1]
    assert check_read_state(sample['input'],sample['target'],expected_value=7)
    assert not check_read_state(sample['input'],sample['target'],expected_value=8)
    target=copy.deepcopy(sample['target']);target['task_revision']+=1
    assert not check_read_state(sample['input'],target,expected_value=7)


def test_fixture_does_not_leak_expected_value_in_initial_snapshot():
    simulator=ReadStateSimulator(938473)
    snapshot=simulator.initial()
    assert '938473' not in json.dumps(snapshot)
    assert simulator.read(snapshot)['observations'][0]['data']['value']==938473


def test_teacher_pilot_waits_and_never_auto_accepts(tmp_path):
    output=tmp_path/'teacher_pilot'
    summary=run_teacher_pilot(output)
    assert summary['status']=='WAITING_TEACHER'
    assert len(summary['requests'])==2
    assert not (output/'review.jsonl').exists()
    with pytest.raises(ValueError,match='WAITING_TEACHER'):
        collect_teacher_pilot(output,expected_value=7)


def test_teacher_pilot_collects_valid_responses_as_pending(tmp_path):
    from distill.teacher import WorkspaceTeacher
    from distill.mock_teacher import MockTeacher
    output=tmp_path/'teacher_pilot'
    summary=run_teacher_pilot(output)
    teacher=WorkspaceTeacher(output/'teacher')
    for index,item in enumerate(summary['requests']):
        request=teacher._read(output/'teacher'/'requests'/f"{item['request_id']}.jsonl")
        snapshot=request['payload']['snapshot']
        if index==0:
            action={'type':'call_tools','calls':[{'proposal_id':'p1','name':'test.read_state','version':'1.0.0','depends_on':[],'arguments':{},'argument_sources':{}}]}
            refs=[]
        else:
            action={'type':'finish','outcome':'success','message':'xong','criteria_results':[{'criterion_id':'c1','status':'met','evidence_refs':['obs_state']}]}
            refs=['obs_state']
        target={'schema_version':'root-decision/2.0','request_id':snapshot['request_id'],
                'task_id':snapshot['task_id'],'task_revision':snapshot['task_revision'],
                'decision':action,'evidence_refs':refs}
        response=MockTeacher({('agent',item['request_id']):target}).respond(request)
        WorkspaceTeacher._write(output/'teacher'/'responses'/f"{item['request_id']}.jsonl",response)
    result=collect_teacher_pilot(output,expected_value=7)
    assert result['status']=='REVIEW_PENDING' and result['records']==2
    records=[json.loads(line) for line in (output/'review.jsonl').read_text(encoding='utf-8').splitlines()]
    assert all(row['review']['status']=='PENDING' for row in records)
    assert all(row['record']['provenance']['train_eligible'] is True for row in records)
