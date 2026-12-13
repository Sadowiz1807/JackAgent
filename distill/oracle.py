"""Deterministic fixture oracle. No teacher scoring; unsupported packs fail closed."""
from contracts.schema import validate_schema


def check_read_state(snapshot, decision, *, expected_value):
    """Pilot only: test.read_state then evidence-backed finish, exact public value."""
    validate_schema(decision, 'root-decision-2.0')
    for key in ('task_id', 'request_id', 'task_revision'):
        if decision[key] != snapshot[key]:
            return False
    action = decision['decision']
    if action['type'] == 'call_tools':
        return action['calls'] == [{'proposal_id':'p1','name':'test.read_state','version':'1.0.0',
                                  'depends_on':[], 'arguments':{}, 'argument_sources':{}}]
    if action['type'] != 'finish' or action['outcome'] != 'success':
        return False
    observations = {o['id']:o for o in snapshot['observations']}
    result = action['criteria_results']
    if len(result) != 1 or result[0]['criterion_id'] != 'c1' or result[0]['status'] != 'met':
        return False
    for ref in result[0]['evidence_refs']:
        obs = observations.get(ref)
        if (obs and obs['source']=='test.read_state' and obs['data']=={'value':expected_value}
                and obs.get('verification',{}).get('status')=='verified'):
            return True
    return False
