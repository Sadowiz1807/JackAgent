"""Validate candidates and build target-only training text. Not a trainer."""
import copy
from contracts.schema import validate_schema
from contracts.serialize import serialize_canonical, serialize_prompt
from .splits import validate_splits


def validate_candidates(records, independent_check):
    validate_splits(records)
    validated = []
    for record in records:
        if record.get('dataset_version') != 'root-sft/2.0':
            raise ValueError('unsupported dataset version')
        provenance = record.get('provenance', {})
        if provenance.get('source') == 'mock_fixture' or provenance.get('train_eligible') is False:
            raise ValueError('mock/diagnostic fixtures are not eligible for training')
        review = record.get('review', {})
        if review.get('status') != 'ACCEPTED' or not review.get('reviewer') or not review.get('reviewed_at'):
            raise ValueError('candidate lacks explicit human acceptance')
        snapshot, target = record['input'], record['target']
        version = snapshot.get('schema_version')
        schema = {'root-step/2.0':'root-step-2.0','root-step/2.1':'root-step-2.1'}.get(version)
        if not schema:
            raise ValueError('unsupported input contract')
        validate_schema(snapshot, schema)
        validate_schema(target, 'root-decision-2.0')
        for key in ('request_id','task_id','task_revision'):
            if snapshot[key] != target[key]:
                raise ValueError('target does not echo its snapshot')
        # Caller must verify semantic grounding, oracle and episode eligibility.
        if independent_check(copy.deepcopy(record)) is not True:
            raise ValueError('candidate fails independent oracle/episode check')
        validated.append(copy.deepcopy(record))
    return validated


def training_record(sample, system_policy):
    """Explicit allowlist prevents review/oracle/original utterance entering prompt."""
    return {'prompt': [{'role':'system','content':system_policy},
                       {'role':'user','content':serialize_prompt(sample['input'])}],
            'completion':[{'role':'assistant','content':serialize_canonical(sample['target'])}]}
