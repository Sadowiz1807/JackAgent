import io
import json
import pytest
from distill.api_teacher import APIConfig, APITeacher


def test_config_missing(monkeypatch):
    for key in ('TEACHER_BASE_URL', 'TEACHER_API_KEY', 'TEACHER_MODEL'):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(ValueError):
        APIConfig.from_env()


def test_no_request_without_approval():
    teacher = APITeacher(APIConfig('https://example.invalid/v1', 'test-secret', 'test'))
    with pytest.raises(ValueError, match='consent'):
        teacher.predict('scenario_author', {})
    assert 'test-secret' not in repr(teacher.config)


def test_usage_required_and_errors_sanitized():
    def opener(*args, **kwargs):
        return io.BytesIO(b'{}')
    teacher = APITeacher(APIConfig('https://example.invalid/v1', 'test-secret', 'test'), opener)
    with pytest.raises(RuntimeError, match='retain budget') as error:
        teacher.predict('scenario_author', {}, approved=True)
    assert 'test-secret' not in str(error.value)


def test_valid_response_stays_pending():
    response = {'usage': {'prompt_tokens': 2, 'completion_tokens': 3, 'total_tokens': 5},
                'choices': [{'finish_reason': 'stop', 'message': {'content': '{"draft":true}'}}]}
    def opener(request, **kwargs):
        body = json.loads(request.data)
        assert len(body['messages']) == 2
        return io.BytesIO(json.dumps(response).encode())
    teacher = APITeacher(APIConfig('https://example.invalid/v1', 'test-secret', 'test'), opener)
    result = teacher.predict('scenario_author', {}, approved=True)
    assert result['review_status'] == 'PENDING'
    assert result['usage']['total_tokens'] == 5
