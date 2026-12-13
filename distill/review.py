"""JSONL review artifact, distinct from root-sft; human acceptance is never inferred."""
import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def export_records(records, path):
    seen = set()
    with Path(path).open('x', encoding='utf-8') as stream:
        for original in records:
            record = copy.deepcopy(original)
            if record['id'] in seen:
                raise ValueError('duplicate record ID')
            seen.add(record['id'])
            wrapper = {'format': 'distill-review/1.0', 'record': record, 'base_hash': digest(original),
                       'review': {'status': 'PENDING', 'reviewer': '', 'reviewed_at': ''}}
            stream.write(json.dumps(wrapper, ensure_ascii=False, allow_nan=False) + '\n')


def import_records(path, originals, reviewer, revalidate):
    """Caller persists returned audit atomically. No source record is modified."""
    if not reviewer.strip():
        raise ValueError('confirmed reviewer identity required')
    staged, audit, seen = [], [], set()
    with Path(path).open(encoding='utf-8-sig') as stream:
        for line in stream:
            item = json.loads(line)
            if set(item) != {'format', 'record', 'base_hash', 'review'} or item['format'] != 'distill-review/1.0':
                raise ValueError('invalid review envelope')
            record = item['record']; identity = record['id']
            if identity in seen or identity not in originals:
                raise ValueError('duplicate or unknown ID')
            seen.add(identity)
            original = originals[identity]
            if item['base_hash'] != digest(original):
                raise ValueError('stale review source')
            # Only target can change in sample review; source edits need a new version.
            editable = {'target'} if original.get('kind') == 'sample' else set()
            before = {k: v for k, v in original.items() if k not in editable}
            after = {k: v for k, v in record.items() if k not in editable}
            if before != after:
                raise ValueError('source/provenance changes require new source version')
            decision = item['review']['status']
            if decision not in {'PENDING', 'ACCEPTED', 'REJECTED'}:
                raise ValueError('invalid review decision')
            if decision != 'ACCEPTED':
                continue
            if revalidate(copy.deepcopy(record)) is not True:
                raise ValueError('accepted record fails independent validation')
            approved = copy.deepcopy(record)
            approved['review'] = {'status': 'ACCEPTED', 'reviewer': reviewer,
                                  'reviewed_at': datetime.now(timezone.utc).isoformat()}
            staged.append(approved)
            audit.append({'id': identity, 'base_hash': item['base_hash'], 'target_hash': digest(record),
                          'reviewer': reviewer, 'import_key': digest([identity, item['base_hash'], digest(record), reviewer])})
    return staged, audit
