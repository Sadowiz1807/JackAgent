import copy
import json
import pytest
from distill.runner import run_mock_pilot
from distill.oracle import check_read_state
from distill.simulator import ReadStateSimulator


def test_mock_pilot_produces_review_pending(tmp_path):
    output=tmp_path/'pilot'
    result=run_mock_pilot(output)
    assert result['terminal_verified'] and not result['student_executed']
    records=[json.loads(line) for line in (output/'review.jsonl').read_text(encoding='utf-8').splitlines()]
    assert len(records)==2
    assert all(r['review']['status']=='PENDING' for r in records)
    assert all(r['record']['provenance']['train_eligible'] is False for r in records)
    assert len(list((output/'teacher'/'accepted').glob('*.jsonl')))==2
    with pytest.raises(FileExistsError):run_mock_pilot(output)


def test_oracle_wrong_result_rejected(tmp_path):
    run_mock_pilot(tmp_path/'pilot')
    records=[json.loads(line)['record'] for line in (tmp_path/'pilot/review.jsonl').read_text(encoding='utf-8').splitlines()]
    sample=records[-1]
    assert check_read_state(sample['input'],sample['target'],expected_value=7)
    assert not check_read_state(sample['input'],sample['target'],expected_value=8)
    target=copy.deepcopy(sample['target']);target['task_revision']+=1
    assert not check_read_state(sample['input'],target,expected_value=7)


def test_fixture_does_not_leak_expected_value_in_initial_snapshot():
    simulator=ReadStateSimulator(938473)
    snapshot=simulator.initial()
    assert '938473' not in json.dumps(snapshot)
    assert simulator.read(snapshot)['observations'][0]['data']['value']==938473
