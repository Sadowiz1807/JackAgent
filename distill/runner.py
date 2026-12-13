"""Mock two-step handoff demonstration, not SM rollout or production Harness."""
import json
from pathlib import Path
from .simulator import ReadStateSimulator
from .oracle import check_read_state
from .teacher import WorkspaceTeacher
from .mock_teacher import MockTeacher
from .review import export_records
from .sandbox import SandboxPolicy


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


def run_teacher_pilot(output_dir, *, scenario_id='fixture_read', value=7,
                      request_id='req_001', read_request_id='req_002', task_id='task_1',
                      sandbox_policy=None):
    """Write the first TM request and pause at WAITING_TEACHER.

    The next snapshot is created only after the current TM decision is
    validated; this is a pause/resume episode, not a precomputed fixture pair.
    """
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    policy = (sandbox_policy or SandboxPolicy()).validate()
    simulator = ReadStateSimulator(value, request_id=request_id, read_request_id=read_request_id, task_id=task_id)
    teacher = WorkspaceTeacher(output / 'teacher')
    snapshot = simulator.initial()
    request = teacher.submit('teacher_1', scenario_id, 'agent', {'snapshot': snapshot},
                             context_policy='public_only_fresh_session', sandbox=policy.context())
    summary = {'mode': 'teacher_workspace', 'step': 1, 'status': 'WAITING_TEACHER',
               'scope': 'fixture_handoff_not_real_rollout', 'real_rollout': False,
               'scenario_id': scenario_id, 'request_id': 'teacher_1', 'request_hash': request['request_hash'],
               'sandbox': policy.context(), 'episode_terminal': False, 'review_status': 'NOT_CREATED',
               'train_eligible': False, 'student_executed': False}
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    (output / 'events.json').write_text(json.dumps(simulator.events, ensure_ascii=False, indent=2), encoding='utf-8')
    return summary


def advance_teacher_pilot(output_dir, *, expected_value, read_request_id='req_002', task_id=None):
    """Consume the current TM response, validate it, then create the next state."""
    output = Path(output_dir)
    teacher = WorkspaceTeacher(output / 'teacher')
    requests = sorted((output / 'teacher' / 'requests').glob('*.jsonl'))
    if not requests:
        raise ValueError('no teacher request')
    latest = requests[-1]
    request_id = latest.stem
    request = teacher._read(latest)
    receipt = teacher.receive(request_id, lambda req, answer: check_read_state(
        req['payload']['snapshot'], answer, expected_value=expected_value))
    if receipt is None:
        raise ValueError(f'{request_id} is WAITING_TEACHER')
    response = receipt['response']
    if response['status'] == 'blocked':
        summary = {'mode': 'teacher_workspace', 'status': 'QUARANTINED',
                   'scope': 'fixture_handoff_not_real_rollout', 'real_rollout': False,
                   'request_id': request_id, 'reason': 'teacher_blocked',
                   'episode_terminal': False, 'train_eligible': False}
    else:
        decision = response['output']['decision']
        if decision['type'] == 'finish':
            summary = {'mode': 'teacher_workspace', 'status': 'EPISODE_TERMINAL',
                       'scope': 'fixture_handoff_not_real_rollout', 'real_rollout': False,
                       'request_id': request_id, 'episode_terminal': True,
                       'train_eligible': False}
        elif decision['type'] == 'call_tools' and len(requests) == 1:
            snapshot = request['payload']['snapshot']
            simulator = ReadStateSimulator(expected_value, request_id=snapshot['request_id'],
                                           read_request_id=read_request_id,
                                           task_id=task_id or snapshot['task_id'])
            next_snapshot = simulator.read(snapshot)
            next_request = teacher.submit('teacher_2', request['scenario_id'], 'agent',
                                          {'snapshot': next_snapshot},
                                          context_policy='public_only_fresh_session',
                                          sandbox=request.get('sandbox'))
            summary = {'mode': 'teacher_workspace', 'step': 2, 'status': 'WAITING_TEACHER',
                       'scope': 'fixture_handoff_not_real_rollout', 'real_rollout': False,
                       'scenario_id': request['scenario_id'],
                       'request_id': 'teacher_2', 'request_hash': next_request['request_hash'],
                       'episode_terminal': False, 'train_eligible': False}
        else:
            raise ValueError('unexpected teacher decision for this step')
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    return summary


def collect_teacher_pilot(output_dir, *, expected_value, validator=None, store_path=None, split='train'):
    """Validate TM responses and export review.jsonl with PENDING status.

    The private oracle value is passed by the caller and never written into the
    teacher request. User review still decides ACCEPTED/REJECTED. Candidate
    source is registered before review so review import cannot bootstrap source.
    """
    output = Path(output_dir)
    teacher = WorkspaceTeacher(output / 'teacher')
    requests = sorted((output / 'teacher' / 'requests').glob('*.jsonl'))
    if not requests:
        raise ValueError('no teacher requests found')
    validator = validator or (lambda req, answer: check_read_state(
        req['payload']['snapshot'], answer, expected_value=expected_value))
    candidates = []
    quarantined = []
    for path in requests:
        request_id = path.stem
        receipt = teacher.receive(request_id, validator)
        if receipt is None:
            raise ValueError(f'{request_id} is WAITING_TEACHER')
        response = receipt['response']
        if response['status'] == 'blocked':
            quarantined.append({'request_id': request_id, 'reason': 'teacher_blocked'})
            continue
        request = teacher._read(path)
        scenario_id = request['scenario_id']
        decision_type = response['output'].get('decision', {}).get('type')
        sample_id = f'workspace_sample_{scenario_id}_{request_id}'
        candidate = {
            'id': sample_id, 'kind': 'sample', 'dataset_version': 'root-sft/2.0',
            'sample_id': sample_id, 'episode_id': f'{scenario_id}_episode',
            'scenario_id': scenario_id, 'family_id': scenario_id, 'root_id': scenario_id,
            'split_group_id': scenario_id, 'split': split, 'difficulty': 'easy',
            'input': request['payload']['snapshot'], 'target': response['output'],
            'provenance': {'source': 'workspace_teacher', 'teacher_role': 'agent',
                           'oracle_verified': True, 'episode_terminal': True,
                           'train_eligible': False, 'review_status': 'PENDING'},
        }
        if decision_type == 'finish':
            candidate['completion_source'] = 'model_finish'
        candidates.append(candidate)
    if store_path is not None:
        from .store import ReviewStore
        store = ReviewStore(store_path)
        try:
            store.register(candidates)
        finally:
            store.close()
    if not candidates:
        raise ValueError('all teacher responses were blocked/quarantined')
    if candidates[-1]['target']['decision']['type'] != 'finish':
        raise ValueError('episode is not terminal: last decision is not finish')
    export_records(candidates, output / 'review.jsonl')
    summary = {'mode': 'teacher_workspace', 'status': 'REVIEW_PENDING', 'records': len(candidates),
               'scope': 'fixture_handoff_not_real_rollout', 'real_rollout': False,
               'quarantined': quarantined, 'review_status': 'PENDING', 'train_eligible': False,
               'store': str(store_path) if store_path else None}
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    return summary
