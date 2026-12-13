import copy
import json
import pytest
from distill.runner import run_mock_pilot, run_teacher_pilot, advance_teacher_pilot, collect_teacher_pilot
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
    assert summary['request_id']=='teacher_1' and summary['episode_terminal'] is False
    assert not (output/'review.jsonl').exists()
    with pytest.raises(ValueError,match='WAITING_TEACHER'):
        collect_teacher_pilot(output,expected_value=7)


def _target_for(snapshot, index):
    if index==0:
        action={'type':'call_tools','calls':[{'proposal_id':'p1','name':'test.read_state','version':'1.0.0','depends_on':[],'arguments':{},'argument_sources':{}}]}
        refs=[]
    else:
        action={'type':'finish','outcome':'success','message':'xong','criteria_results':[{'criterion_id':'c1','status':'met','evidence_refs':['obs_state']}]}
        refs=['obs_state']
    return {'schema_version':'root-decision/2.0','request_id':snapshot['request_id'],
            'task_id':snapshot['task_id'],'task_revision':snapshot['task_revision'],
            'decision':action,'evidence_refs':refs}


def test_teacher_pilot_collects_only_after_terminal(tmp_path):
    from distill.teacher import WorkspaceTeacher
    from distill.mock_teacher import MockTeacher
    output=tmp_path/'teacher_pilot'
    summary=run_teacher_pilot(output)
    teacher=WorkspaceTeacher(output/'teacher')
    request=teacher._read(output/'teacher'/'requests'/'teacher_1.jsonl')
    response=MockTeacher({('agent','teacher_1'):_target_for(request['payload']['snapshot'],0)}).respond(request)
    WorkspaceTeacher._write(output/'teacher'/'responses'/'teacher_1.jsonl',response)
    advanced=advance_teacher_pilot(output,expected_value=7)
    assert advanced['status']=='WAITING_TEACHER' and advanced['request_id']=='teacher_2'
    request2=teacher._read(output/'teacher'/'requests'/'teacher_2.jsonl')
    response2=MockTeacher({('agent','teacher_2'):_target_for(request2['payload']['snapshot'],1)}).respond(request2)
    WorkspaceTeacher._write(output/'teacher'/'responses'/'teacher_2.jsonl',response2)
    terminal=advance_teacher_pilot(output,expected_value=7)
    assert terminal['status']=='EPISODE_TERMINAL'
    result=collect_teacher_pilot(output,expected_value=7)
    assert result['status']=='REVIEW_PENDING' and result['records']==2
    records=[json.loads(line) for line in (output/'review.jsonl').read_text(encoding='utf-8').splitlines()]
    assert all(row['review']['status']=='PENDING' for row in records)
    assert all(row['record']['provenance']['oracle_verified'] is True for row in records)
    assert all(row['record']['provenance']['episode_terminal'] is True for row in records)


def test_blocked_teacher_response_is_quarantined_not_candidate(tmp_path):
    from distill.teacher import WorkspaceTeacher
    output=tmp_path/'teacher_pilot'
    run_teacher_pilot(output)
    teacher=WorkspaceTeacher(output/'teacher')
    request=teacher._read(output/'teacher'/'requests'/'teacher_1.jsonl')
    response={'format':'teacher-response/1.0','request_id':'teacher_1','request_hash':request['request_hash'],
              'role':'agent','status':'blocked','output':{'reason':'cannot decide'},
              'teacher':{'agent':'deepseek-harness','session_id':'tm-blocked','context_isolated':True}}
    WorkspaceTeacher._write(output/'teacher'/'responses'/'teacher_1.jsonl',response)
    result=advance_teacher_pilot(output,expected_value=7)
    assert result['status']=='QUARANTINED'
    with pytest.raises(ValueError,match='quarantined'):
        collect_teacher_pilot(output,expected_value=7)
