"""Offline scenario records. Explicit projections, never merge private data into prompts."""
import copy
from .review import digest
from contracts.schema import validate_schema


def validate_scenario(record):
    required = {'scenario_id', 'version', 'family_id', 'source_group_id', 'public_snapshot',
                'private_user', 'oracle', 'review'}
    if set(record) != required:
        raise ValueError('scenario fields must match the scenario record contract')
    for key in ('scenario_id', 'family_id', 'source_group_id'):
        if not isinstance(record[key], str) or not record[key]:
            raise ValueError(f'{key} required')
    if type(record['version']) is not int or record['version'] < 1:
        raise ValueError('positive scenario version required')
    snapshot = record['public_snapshot']
    name = {'root-step/2.0': 'root-step-2.0', 'root-step/2.1': 'root-step-2.1'}.get(snapshot.get('schema_version'))
    if not name:
        raise ValueError('unsupported snapshot')
    validate_schema(snapshot, name)
    if not isinstance(record['private_user'], dict) or not isinstance(record['oracle'], dict):
        raise ValueError('private user and oracle must be separate mappings')
    review = record['review']
    if set(review) != {'status','reviewer','reviewed_at'} or review['status'] not in {'PENDING','ACCEPTED','REJECTED'}:
        raise ValueError('invalid scenario review')
    if review['status'] == 'ACCEPTED' and not all(isinstance(review[k],str) and review[k].strip() for k in ('reviewer','reviewed_at')):
        raise ValueError('accepted scenario requires human audit')
    return True


class Scenario:
    def __init__(self, record):
        validate_scenario(record)
        self._record = copy.deepcopy(record)
        self.source_hash = digest(record)

    def require_accepted(self):
        if self._record['review']['status'] != 'ACCEPTED':
            raise ValueError('scenario not accepted by user')

    def agent_context(self):
        self.require_accepted()
        return {'snapshot': copy.deepcopy(self._record['public_snapshot'])}

    def user_context(self, question, branch_dialogue):
        self.require_accepted()
        return {'user_scenario': copy.deepcopy(self._record['private_user']),
                'question': copy.deepcopy(question), 'dialogue': copy.deepcopy(branch_dialogue)}

    def oracle_context(self):
        self.require_accepted()
        return copy.deepcopy(self._record['oracle'])
