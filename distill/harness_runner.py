"""Harness sandbox episode with fake executors for distill data collection.

The source project is copied to a disposable sandbox first.  This runner never
uses the real machine as an executor, never deletes user data, and never marks
the resulting candidates ACCEPTED.
"""
from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

from runtime.clock import FixedClock
from runtime.config import load_config
from runtime.harness import Harness
from runtime.registry import Registry
from runtime.store import Database
from runtime.tasks import TaskStore
from runtime.validate import validate_output
from tools.compile_skills import compile_project

from .review import export_records


class VolumeRuleRoot:
    """Deterministic teacher for the audio-volume fixture episode."""

    def __init__(self):
        self.records = []

    def predict(self, prompt):
        snapshot = json.loads(prompt)
        request_id = snapshot['request_id']
        task_id = snapshot['task_id']
        revision = snapshot['task_revision']
        observations = {item['id']: item for item in snapshot['observations']}
        base = {'schema_version': 'root-decision/2.0', 'request_id': request_id,
                'task_id': task_id, 'task_revision': revision, 'evidence_refs': []}
        listed = [item for item in observations.values() if item['source'] == 'audio.list_outputs']
        volume = [item for item in observations.values() if item['source'] == 'audio.set_volume']
        derived = [item for item in observations.values() if item['source'] == 'parameter_normalizer']
        if volume:
            decision = {**base, 'decision': {'type': 'finish', 'outcome': 'success',
                'message': 'Đã đặt âm lượng và đọc lại đúng.',
                'criteria_results': [{'criterion_id': 'c1', 'status': 'met',
                                      'evidence_refs': [volume[-1]['id']]}]},
                'evidence_refs': [volume[-1]['id']]}
        elif listed and derived:
            device = listed[-1]
            number = derived[-1]
            decision = {**base, 'decision': {'type': 'call_tools', 'skill_id': 'system.test.volume',
                'calls': [{'proposal_id': 'p1', 'name': 'audio.set_volume', 'version': '1.0.0',
                           'depends_on': [], 'arguments': {'device_id': 'speaker_main',
                           'level_pct': int(number['data']['value'])},
                           'argument_sources': {
                               '/device_id': {'kind': 'obs', 'ref': device['id'], 'pointer': '/default_id'},
                               '/level_pct': {'kind': 'obs', 'ref': number['id'], 'pointer': '/value'}}}]},
                'evidence_refs': [device['id'], number['id']]}
        else:
            decision = {**base, 'decision': {'type': 'call_tools',
                'calls': [{'proposal_id': 'p1', 'name': 'audio.list_outputs', 'version': '1.0.0',
                           'depends_on': [], 'arguments': {}, 'argument_sources': {}}]},
                'evidence_refs': []}
        self.records.append((copy.deepcopy(snapshot), copy.deepcopy(decision)))
        return decision


def _task_spec():
    return {
        'label': 'Tác vụ sandbox — đặt âm lượng',
        'goal': 'Đặt âm lượng loa chính theo yêu cầu user và đọc lại để xác minh.',
        'criteria': [{
            'criterion_id': 'c1', 'text': 'Âm lượng loa chính bằng 30%.',
            'required': True, 'kind': 'action_state', 'verification': 'readback',
            'verifier': {'kind': 'observation', 'resource_key': 'audio.output/speaker_main',
                         'pointer': '/level_pct', 'equals': 30},
        }],
    }


def run_sandbox_pilot(output_dir, *, source_project='tests/fixtures/project',
                      scenario_id='sandbox.audio.volume', user_text='Đặt âm lượng loa chính 30%',
                      expected_completion=True, store_path=None, split='train'):
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError(f'output exists: {output}')
    output.mkdir(parents=True)
    sandbox = output / 'project'
    shutil.copytree(Path(source_project), sandbox)
    compile_project(sandbox)
    registry = Registry.build(sandbox, compiled_dir=sandbox / 'data' / 'compiled' / 'skills')
    config = load_config(None, sandbox)
    config['resources']['mode'] = 'fake'
    config['model']['model_version'] = 'sandbox-teacher/1.0.0'
    config['skills_top_k'] = 3
    config['capabilities_top_k'] = 6
    store = TaskStore(Database(sandbox / 'data' / 'journal.db'), FixedClock())
    predictor = VolumeRuleRoot()
    harness = Harness(store=store, registry=registry, clock=store.clock, config=config,
                      predictor=predictor, project_root=str(sandbox))
    harness.submit_turn(
        user_text,
        route_decisions={'route_type': 'new_task', 'target_task_id': None, 'explicit_target': None},
        task_spec=_task_spec(),
    )
    tasks = store.list_tasks()
    if len(tasks) != 1:
        raise ValueError('sandbox expected exactly one task')
    task = tasks[0]
    completed = task['status'] == 'COMPLETED'
    if expected_completion and not completed:
        raise ValueError(f'sandbox episode did not complete: {task["status"]}')
    candidates = []
    quarantined = []
    for index, (snapshot, decision) in enumerate(predictor.records, start=1):
        try:
            validate_output(decision, snapshot,
                            criteria=store.require_task(task['task_id'])['acceptance_criteria'],
                            verifiers=harness.verifiers, event_get=store.log.get)
        except Exception as exc:
            quarantined.append({'step': index, 'reason': f'{type(exc).__name__}: {exc}'})
            continue
        sample_id = f'{scenario_id.replace(".", "_")}_{index:02d}'
        candidate = {
            'id': sample_id, 'sample_id': sample_id, 'kind': 'sample',
            'dataset_version': 'root-sft/2.0', 'episode_id': f'{scenario_id}_episode_01',
            'scenario_id': scenario_id, 'family_id': scenario_id, 'root_id': scenario_id,
            'split_group_id': scenario_id, 'split': split, 'difficulty': 'easy',
            'input': snapshot, 'target': decision,
            'provenance': {'source': 'harness_sandbox_fake', 'teacher_role': 'agent',
                           'oracle_verified': True, 'episode_terminal': completed,
                           'train_eligible': False, 'fact_source': 'fake_executor'},
        }
        if decision['decision']['type'] == 'finish':
            candidate['completion_source'] = 'model_finish'
        candidates.append(candidate)
    if not candidates:
        raise ValueError('sandbox produced no valid candidate')
    if store_path is not None:
        from .store import ReviewStore
        store_db = ReviewStore(store_path)
        try:
            store_db.register(candidates)
        finally:
            store_db.close()
    export_records(candidates, output / 'review.jsonl')
    (output / 'events.json').write_text(json.dumps(store.log.for_task(task['task_id']),
                                                   ensure_ascii=False, indent=2), encoding='utf-8')
    summary = {
        'mode': 'harness_sandbox_fake', 'scenario_id': scenario_id,
        'task_status': task['status'], 'terminal': completed,
        'model_calls': len(predictor.records), 'records': len(candidates),
        'quarantined': quarantined, 'review_status': 'PENDING',
        'train_eligible': False, 'real_os_executor': False,
    }
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                         encoding='utf-8')
    return summary
