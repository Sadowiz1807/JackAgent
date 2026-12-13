"""Mock two-step handoff demonstration, not SM rollout or production Harness."""
import json
from pathlib import Path
from .simulator import ReadStateSimulator
from .oracle import check_read_state
from .teacher import WorkspaceTeacher
from .mock_teacher import MockTeacher
from .review import export_records


def run_mock_pilot(output_dir):
    output=Path(output_dir)
    output.mkdir(parents=True,exist_ok=False)
    simulator=ReadStateSimulator()
    teacher=WorkspaceTeacher(output/'teacher')
    snapshot=simulator.initial()
    candidates=[]
    for index in range(2):
        action=({'type':'call_tools','calls':[{'proposal_id':'p1','name':'test.read_state','version':'1.0.0',
                    'depends_on':[],'arguments':{},'argument_sources':{}}]} if index==0 else
                {'type':'finish','outcome':'success','message':'Đã đọc giá trị thử nghiệm.',
                 'criteria_results':[{'criterion_id':'c1','status':'met','evidence_refs':['obs_state']}]})
        target={'schema_version':'root-decision/2.0','request_id':snapshot['request_id'],
                'task_id':snapshot['task_id'],'task_revision':snapshot['task_revision'],
                'decision':action,'evidence_refs':[] if index==0 else ['obs_state']}
        request_id=f'pilot_{index+1}'
        request=teacher.submit(request_id,'fixture_read','agent',{'snapshot':snapshot},context_policy='public_only_fresh_session')
        mock=MockTeacher({('agent',request_id):target})
        response=mock.respond(request)
        WorkspaceTeacher._write(output/'teacher'/'responses'/f'{request_id}.jsonl',response)
        receipt=teacher.receive(request_id,lambda req,answer:check_read_state(req['payload']['snapshot'],answer,expected_value=simulator.value))
        candidates.append({'id':f'fixture_sample_{index+1}','kind':'sample','dataset_version':'root-sft/2.0',
            'sample_id':f'fixture_sample_{index+1}','episode_id':'fixture_episode','scenario_id':'fixture_read',
            'family_id':'fixture_read','root_id':'fixture_read','split_group_id':'fixture_read','split':'dev',
            'difficulty':'easy','input':snapshot,'target':receipt['response']['output'],
            'completion_source':'model_finish','provenance':{'source':'mock_fixture','train_eligible':False}})
        if index==0:snapshot=simulator.read(snapshot)
    export_records(candidates,output/'review.jsonl')
    (output/'events.json').write_text(json.dumps(simulator.events,ensure_ascii=False,indent=2),encoding='utf-8')
    summary={'mode':'mock','steps':2,'terminal_verified':True,'review_status':'PENDING',
             'train_eligible':False,'student_executed':False,'real_rollout_enabled':False}
    (output/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    return summary


def run_teacher_pilot(output_dir):
    """Write real TM requests and stop at WAITING_TEACHER. No mock output."""
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    simulator = ReadStateSimulator()
    teacher = WorkspaceTeacher(output / 'teacher')
    snapshot = simulator.initial()
    requests = []
    for index in range(2):
        request_id = f'teacher_{index + 1}'
        request = teacher.submit(request_id, 'fixture_read', 'agent', {'snapshot': snapshot},
                                 context_policy='public_only_fresh_session')
        requests.append({'request_id': request_id, 'request_hash': request['request_hash']})
        if index == 0:
            snapshot = simulator.read(snapshot)
    summary = {'mode': 'teacher_workspace', 'steps': 2, 'status': 'WAITING_TEACHER',
               'requests': requests, 'review_status': 'NOT_CREATED',
               'train_eligible': False, 'student_executed': False}
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    (output / 'events.json').write_text(json.dumps(simulator.events, ensure_ascii=False, indent=2), encoding='utf-8')
    return summary


def collect_teacher_pilot(output_dir, *, expected_value, validator=None):
    """Validate TM responses and export review.jsonl with PENDING status.

    The private oracle value is passed by the caller and never written into the
    teacher request. User review still decides ACCEPTED/REJECTED.
    """
    output = Path(output_dir)
    teacher = WorkspaceTeacher(output / 'teacher')
    requests = sorted((output / 'teacher' / 'requests').glob('*.jsonl'))
    if not requests:
        raise ValueError('no teacher requests found')
    validator = validator or (lambda req, answer: check_read_state(
        req['payload']['snapshot'], answer, expected_value=expected_value))
    candidates = []
    for path in requests:
        request_id = path.stem
        receipt = teacher.receive(request_id, validator)
        if receipt is None:
            raise ValueError(f'{request_id} is WAITING_TEACHER')
        request = teacher._read(path)
        candidates.append({
            'id': f'workspace_sample_{request_id}', 'kind': 'sample', 'dataset_version': 'root-sft/2.0',
            'sample_id': f'workspace_sample_{request_id}', 'episode_id': 'fixture_episode',
            'scenario_id': 'fixture_read', 'family_id': 'fixture_read', 'root_id': 'fixture_read',
            'split_group_id': 'fixture_read', 'split': 'dev', 'difficulty': 'easy',
            'input': request['payload']['snapshot'], 'target': receipt['response']['output'],
            'completion_source': 'workspace_teacher',
            'provenance': {'source': 'workspace_teacher', 'train_eligible': True,
                           'review_status': 'PENDING'},
        })
    export_records(candidates, output / 'review.jsonl')
    summary = {'mode': 'teacher_workspace', 'status': 'REVIEW_PENDING', 'records': len(candidates),
               'review_status': 'PENDING', 'train_eligible': False}
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    return summary
