"""Shared split gate used by offline exporter and model training; no runtime dependency."""
import hashlib
import json

GROUPS = ('scenario_id', 'family_id', 'root_id', 'split_group_id')


def validate_inventory(rows):
    seen, groups = set(), {}
    for row in rows:
        identity = row.get('sample_id')
        if not isinstance(identity, str) or not identity or identity in seen:
            raise ValueError('missing or duplicate sample ID in split inventory')
        seen.add(identity)
        split = row.get('split')
        if split not in {'train','dev','test'}:
            raise ValueError('invalid inventory split')
        for key in GROUPS:
            value = row.get(key)
            if not isinstance(value, str) or not value:
                raise ValueError(f'missing split group {key}')
            group = (key, value)
            if group in groups and groups[group] != split:
                raise ValueError(f'cross-split leakage: {key}={value}')
            groups[group] = split


def inventory_hash(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def bind_records(records, inventory):
    validate_inventory(inventory)
    validate_inventory(records)
    by_id = {row['sample_id']: row for row in inventory}
    for record in records:
        row = by_id.get(record['sample_id'])
        if row is None:
            raise ValueError('dataset sample missing from split inventory')
        if any(record.get(key) != row.get(key) for key in ('split', *GROUPS)):
            raise ValueError('dataset split/group differs from inventory')
