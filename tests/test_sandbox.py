import json

import pytest

from distill.sandbox import SandboxPolicy
from distill.runner import run_teacher_pilot


def test_default_sandbox_is_read_only_and_denies_delete():
    policy = SandboxPolicy().validate()
    context = policy.context()
    assert context['mode'] == 'sandbox_read_only'
    assert context['denied_effects'] == ['write', 'external', 'destructive']
    assert context['allow_delete'] is False
    assert context['enforcement'] == 'context_only_not_os_sandbox'


@pytest.mark.parametrize('kwargs', [
    {'allow_delete': True},
    {'allow_network': True},
    {'allow_process': True},
    {'mode': 'real'},
    {'allowed_roots': ('C:/',)},
])
def test_sandbox_rejects_unsafe_context(kwargs):
    with pytest.raises(ValueError):
        SandboxPolicy(**kwargs).validate()


def test_teacher_request_carries_sandbox_context(tmp_path):
    output = tmp_path / 'pilot'
    summary = run_teacher_pilot(output)
    request = json.loads((output / 'teacher' / 'requests' / 'teacher_1.jsonl').read_text(encoding='utf-8'))
    assert request['sandbox']['mode'] == 'sandbox_read_only'
    assert request['sandbox']['allow_delete'] is False
    assert summary['sandbox']['allow_network'] is False
