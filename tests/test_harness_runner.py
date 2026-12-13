import json

from distill.harness_runner import run_sandbox_pilot


def test_sandbox_episode_uses_fake_executor_and_terminal_task(tmp_path):
    output = tmp_path / 'sandbox'
    summary = run_sandbox_pilot(output, source_project='tests/fixtures/project')
    assert summary['mode'] == 'harness_sandbox_fake'
    assert summary['task_status'] == 'COMPLETED'
    assert summary['terminal'] is True
    assert summary['real_os_executor'] is False
    assert summary['records'] == 3
    assert summary['review_status'] == 'PENDING'
    rows = [json.loads(line) for line in (output / 'review.jsonl').read_text(encoding='utf-8').splitlines()]
    assert len(rows) == 3
    assert [row['record']['target']['decision']['type'] for row in rows] == [
        'call_tools', 'call_tools', 'finish']
    assert all(row['record']['provenance']['source'] == 'harness_sandbox_fake' for row in rows)
    assert all(row['review']['status'] == 'PENDING' for row in rows)
