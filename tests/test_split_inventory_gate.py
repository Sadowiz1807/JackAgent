import pytest
from contracts.split_integrity import bind_records, validate_inventory


def row(identity='a', split='train', family='f'):
    return {'sample_id':identity,'split':split,'scenario_id':identity,'family_id':family,
            'root_id':identity,'split_group_id':identity}


def test_unrelated_manifest_rejected():
    with pytest.raises(ValueError,match='missing'):bind_records([row()], [row('b')])


def test_wrong_assignment_rejected():
    with pytest.raises(ValueError,match='differs'):bind_records([row()], [row(split='test')])


def test_cross_artifact_family_leakage_rejected():
    with pytest.raises(ValueError,match='leakage'):validate_inventory([row(), row('b','dev')])


def test_valid_inventory_contains_other_splits():
    bind_records([row()], [row(),row('b','dev','other')])
