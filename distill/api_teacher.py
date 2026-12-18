"""Explicit, stateless API transport. Does not unlock real rollout or retry requests."""
import json
import os
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass(frozen=True)
class APIConfig:
    base_url: str = field(repr=False)
    api_key: str = field(repr=False)
    model: str
    timeout: float = 60
    max_tokens: int = 512

    @classmethod
    def from_env(cls):
        values = [os.environ.get(k, '').strip() for k in
                  ('TEACHER_BASE_URL', 'TEACHER_API_KEY', 'TEACHER_MODEL')]
        if not all(values):
            raise ValueError('teacher environment configuration incomplete')
        url = urlsplit(values[0])
        if url.username or url.password or url.query or url.fragment:
            raise ValueError('invalid teacher endpoint configuration')
        if url.scheme != 'https' and not (url.scheme == 'http' and url.hostname in
                                         {'localhost', '127.0.0.1', '::1'}):
            raise ValueError('HTTPS required except loopback')
        return cls(*values)


class APITeacher:
    """One approved request at a time. Caller owns durable cost reservation.

    approved=False is deliberately the default. Unknown usage raises; callers
    must retain their reservation on ANY transport/validation failure.
    """
    def __init__(self, config, opener=None):
        self.config = config
        self.opener = opener or urllib.request.build_opener(_NoRedirect()).open

    def predict(self, role, payload, *, approved=False):
        if not approved:
            raise ValueError('API request requires explicit consent and budget reservation')
        if role not in {'agent', 'label', 'user', 'scenario_author'}:
            raise ValueError('unknown teacher role')
        if role in {'agent', 'label'}:
            if set(payload) != {'snapshot'}:
                raise ValueError('public snapshot only')
            from contracts.schema import validate_schema
            version = payload['snapshot'].get('schema_version')
            if version not in {'root-step/2.0', 'root-step/2.1'}:
                raise ValueError('unsupported snapshot')
            validate_schema(payload['snapshot'], version.replace('/', '-'))
        body = json.dumps({'model': self.config.model, 'stream': False,
            'max_tokens': self.config.max_tokens,
            'messages': [{'role': 'system', 'content':
                f'Role: {role}. Return one JSON object only. No reasoning or chain of thought.'},
                {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}]},
            ensure_ascii=False, allow_nan=False).encode('utf-8')
        request = urllib.request.Request(self.config.base_url.rstrip('/') + '/chat/completions',
            data=body, headers={'Authorization': 'Bearer ' + self.config.api_key,
                                'Content-Type': 'application/json'})
        try:
            with self.opener(request, timeout=self.config.timeout) as response:
                raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError('oversized response')
            record = json.loads(raw)
            usage = record['usage']
            counts = [usage[k] for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')]
            if any(type(n) is not int or n < 0 for n in counts) or sum(counts[:2]) != counts[2]:
                raise ValueError('invalid usage')
            choice = record['choices'][0]
            if choice['finish_reason'] != 'stop':
                raise ValueError('incomplete response')
            output = json.loads(choice['message']['content'])
            if not isinstance(output, dict):
                raise ValueError('object required')
        except Exception:
            # Never expose URL, headers, response body, key or gateway errors.
            raise RuntimeError('teacher request failed; retain budget reservation; no automatic retry') from None
        return {'output': output, 'usage': dict(zip(
            ('prompt_tokens', 'completion_tokens', 'total_tokens'), counts)),
            'model': self.config.model, 'role': role, 'review_status': 'PENDING'}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError('redirect forbidden')
