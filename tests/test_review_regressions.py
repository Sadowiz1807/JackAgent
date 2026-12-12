"""Regression cho review cancellation, UNKNOWN và evidence provenance."""
import sys
import pytest
from runtime.verifiers import verify_criterion
from runtime.authorization import authorize_call
from runtime.errors import HarnessError
from tests.test_evidence_verifiers import _observation, _snapshot


def queue_calls(rig, count=1):
    calls = [{'proposal_id': f'p{i}', 'name': 'test.slow_a', 'version': '1.0.0',
              'depends_on': [], 'arguments': {}, 'argument_sources': {}} for i in range(count)]
    rig.root.push({'decision': {'type': 'call_tools', 'calls': calls}})
    task, _, _ = rig.start()
    return task, rig.store.outbox_rows(['QUEUED'])


def test_cancel_waits_for_all_acknowledgements(rig):
    task, rows = queue_calls(rig, 2)
    for row in rows:
        assert rig.harness.scheduler._mark_dispatching(row)
    rig.harness.cancel(task['task_id'])
    rig.harness.recovery.acknowledge_stop(rows[1]['call_id'])
    assert rig.store.require_task(task['task_id'])['status'] == 'CANCELLING'
    assert len(rig.store.pending_calls(task['task_id'])) == 1
    rig.harness.recovery.acknowledge_stop(rows[0]['call_id'])
    assert rig.store.require_task(task['task_id'])['status'] == 'CANCELLED'


def test_cancel_unknown_remains_recoverable(rig):
    task, rows = queue_calls(rig)
    row = rows[0]
    rig.harness.scheduler._mark_dispatching(row)
    rig.harness.scheduler._commit_unknown(row, 'tool_timeout')
    rig.harness.cancel(task['task_id'])
    assert rig.store.require_task(task['task_id'])['status'] == 'CANCELLING'
    assert rig.store.get_outbox(row['call_id'])['status'] == 'UNKNOWN'
    assert row['call_id'] in rig.harness.recovery.run()['unknown']


def test_unconfirmed_stop_does_not_finalize(rig, monkeypatch):
    task, rows = queue_calls(rig)
    rig.harness.scheduler._mark_dispatching(rows[0])
    rig.harness.cancel(task['task_id'])
    executor = rig.registry.resources.executor('test.slow_a')
    monkeypatch.setattr(sys.modules[executor.__module__], 'reconcile',
                        lambda a, c: {'status': 'stopped_unconfirmed'}, raising=False)
    assert rows[0]['call_id'] in rig.harness.recovery.run()['unknown']
    assert rig.store.require_task(task['task_id'])['status'] == 'CANCELLING'


def test_unknown_exception_blocks_following_resource_call(rig, monkeypatch):
    _, rows = queue_calls(rig, 2)
    invoked = []
    def unknown(intent):
        invoked.append(intent['call_id'])
        return {'status': 'unknown', 'error': 'tool_failed:RuntimeError'}
    monkeypatch.setattr(rig.harness.scheduler, '_invoke', unknown)
    rig.harness.scheduler.dispatch_pending(parallel=False)
    assert invoked == [rows[0]['call_id']]
    assert rig.store.get_outbox(rows[1]['call_id'])['status'] == 'SKIPPED'


@pytest.mark.parametrize('mutation', ['type', 'observation_id', 'data', 'verification', 'task_id'])
def test_provenance_requires_bound_successful_result(mutation):
    obs = _observation()
    event = {'task_id': 'task_1', 'type': 'call_result', 'payload': {
        'status': 'succeeded', 'observation_id': obs['id'], 'data': obs['data'],
        'verification': obs['verification']}}
    if mutation == 'type': event['type'] = 'task_created'
    elif mutation == 'task_id': event['task_id'] = 'task_other'
    elif mutation == 'observation_id': event['payload']['observation_id'] = 'obs_other'
    elif mutation == 'data': event['payload']['data'] = {'level_pct': 99}
    else: event['payload']['verification'] = {'status': 'failed'}
    criterion = {'criterion_id': 'c1', 'kind': 'action_state', 'verifier': {
        'kind': 'observation', 'resource_key': 'audio.output/speaker_main',
        'pointer': '/level_pct', 'equals': 30}}
    assert not verify_criterion(criterion, ['obs_1'], _snapshot([obs]), lambda _: event).ok


def test_real_mode_requires_explicit_grants(rig):
    capability = rig.registry.capability('test.echo', '1.0.0')
    capability['execution']['permission_scope'] = ['test.read']
    with pytest.raises(HarnessError, match='explicit permission'):
        authorize_call({'name': 'test.echo', 'version': '1.0.0'}, registry=rig.registry,
                       policy=rig.config['policy'], skill_id=None, mode='real', granted_scopes=None)
    assert authorize_call({'name': 'test.echo', 'version': '1.0.0'}, registry=rig.registry,
                          policy=rig.config['policy'], skill_id=None, mode='real',
                          granted_scopes=['test.read'])


def test_provenance_accepts_bound_successful_result():
    obs = _observation()
    event = {'task_id': 'task_1', 'type': 'call_result', 'payload': {
        'status': 'succeeded', 'observation_id': obs['id'], 'data': obs['data'],
        'verification': obs['verification']}}
    criterion = {'criterion_id': 'c1', 'kind': 'action_state',
                 'verifier': {'kind': 'observation', 'pointer': '/level_pct', 'equals': 30}}
    assert verify_criterion(criterion, ['obs_1'], _snapshot([obs]), lambda _: event).ok
