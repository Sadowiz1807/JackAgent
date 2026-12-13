"""Verify caller-assigned splits; no implicit ratios or random split of sibling branches."""


def validate_splits(records):
    bindings = {}
    seen = set()
    for record in records:
        identity = record['sample_id']
        if identity in seen:
            raise ValueError('duplicate sample ID')
        seen.add(identity)
        split = record['split']
        if split not in {'train', 'dev', 'test'}:
            raise ValueError('invalid split')
        # Each relationship is a grouping constraint; together they enforce transitive consistency.
        for key in ('scenario_id','family_id','root_id','split_group_id'):
            value = record.get(key)
            if not isinstance(value, str) or not value:
                raise ValueError(f'{key} required for leakage checks')
            group = (key, value)
            if group in bindings and bindings[group] != split:
                raise ValueError(f'leakage across splits: {key}={value}')
            bindings[group] = split
    return True
