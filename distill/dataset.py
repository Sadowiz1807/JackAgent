"""Validate candidates and build target-only training text. Not a trainer."""
import copy
from datetime import datetime
from contracts.schema import validate_schema
from contracts.serialize import serialize_canonical, serialize_prompt
from .splits import validate_splits

FORBIDDEN_TRAIN_SOURCES = {'mock_fixture', 'fixture', 'mock', 'diagnostic'}


def validate_review_time(value):
    try:
        datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError) as exc:
        raise ValueError('reviewed_at must be an ISO-8601 timestamp') from exc


def validate_candidates(records, independent_check, *, required_split='train'):
    """Validate the complete candidate batch before any export.

    The exporter, not the trainer, is the gate.  A candidate must be explicitly
    in the requested split, must not come from a mock/diagnostic source, and
    must carry independent oracle + terminal-episode evidence.
    """
    validate_splits(records)
    validated = []
    for record in records:
        if record.get('dataset_version') != 'root-sft/2.0':
            raise ValueError('unsupported dataset version')
        if record.get('split') != required_split:
            raise ValueError(f'candidate split must be {required_split}')
        provenance = record.get('provenance', {})
        if provenance.get('source') in FORBIDDEN_TRAIN_SOURCES:
            raise ValueError('mock/diagnostic source is not eligible for training')
        if provenance.get('oracle_verified') is not True:
            raise ValueError('candidate lacks independent oracle verification')
        if provenance.get('episode_terminal') is not True:
            raise ValueError('candidate is not from a terminal episode')
        review = record.get('review', {})
        if review.get('status') != 'ACCEPTED' or not review.get('reviewer') or not review.get('reviewed_at'):
            raise ValueError('candidate lacks explicit human acceptance')
        validate_review_time(review['reviewed_at'])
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
        if independent_check(copy.deepcopy(record)) is not True:
            raise ValueError('candidate fails independent oracle/episode check')
        validated.append(copy.deepcopy(record))
    if not validated:
        raise ValueError('candidate batch is empty')
    return validated


def training_record(sample, system_policy):
    """Explicit allowlist prevents review/oracle/original utterance entering prompt."""
    return {'prompt': [{'role':'system','content':system_policy},
                       {'role':'user','content':serialize_prompt(sample['input'])}],
            'completion':[{'role':'assistant','content':serialize_canonical(sample['target'])}]}
