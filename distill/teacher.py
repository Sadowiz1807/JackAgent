"""Workspace handoff for DeepSeek Harness. Never launches an agent or calls an API."""
import copy
import json
import os
import re
from pathlib import Path
from .review import digest

ROLES = {'scenario_author', 'user', 'agent', 'label'}
_ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,95}$')


class WorkspaceTeacher:
    """Immutable requests and responses; validated results may be replayed on resume.

    Files are an audit boundary, not an OS sandbox or authentication system.
    Independent oracle and explicit human review remain required.
    """
    def __init__(self, directory):
        self.directory = Path(directory)
        for part in ('requests', 'responses', 'accepted'):
            (self.directory / part).mkdir(parents=True, exist_ok=True)

    def _path(self, part, request_id):
        if not _ID.fullmatch(request_id):
            raise ValueError('invalid request ID')
        path = self.directory / part / (request_id + '.jsonl')
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError('handoff symlinks forbidden')
        return path

    @staticmethod
    def _write(path, value):
        # Exclusive creation: partial files fail closed on read, never overwrite.
        with path.open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(json.dumps(value, ensure_ascii=False, allow_nan=False) + '\n')
            stream.flush()
            os.fsync(stream.fileno())

    @staticmethod
    def _read(path):
        if path.stat().st_size > 2_000_000:
            raise ValueError('handoff record too large')
        lines = [line for line in path.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
        if len(lines) != 1:
            raise ValueError('expected one JSONL record per request')
        return json.loads(lines[0])

    def submit(self, request_id, scenario_id, role, payload, *, context_policy, sandbox=None):
        if role not in ROLES:
            raise ValueError('unknown teacher role')
        if context_policy not in {'public_only_fresh_session', 'user_private', 'authoring'}:
            raise ValueError('explicit context policy required')
        if role in {'agent', 'label'}:
            if context_policy != 'public_only_fresh_session' or set(payload) != {'snapshot'}:
                raise ValueError('agent/label receives only public snapshot')
            from contracts.schema import validate_schema
            snap = payload['snapshot']
            version = snap.get('schema_version')
            if version not in {'root-step/2.0', 'root-step/2.1'}:
                raise ValueError('unsupported public snapshot')
            validate_schema(snap, version.replace('/', '-'))
        elif role == 'user' and context_policy != 'user_private':
            raise ValueError('user role requires separate private context')
        elif role == 'scenario_author' and context_policy != 'authoring':
            raise ValueError('scenario author context mismatch')
        record = {'format': 'teacher-request/1.0', 'request_id': request_id,
                  'scenario_id': scenario_id, 'role': role, 'context_policy': context_policy,
                  'payload': copy.deepcopy(payload)}
        if sandbox is not None:
            if not isinstance(sandbox, dict) or sandbox.get('mode') != 'sandbox_read_only':
                raise ValueError('sandbox_read_only context required')
            record['sandbox'] = copy.deepcopy(sandbox)
        record['request_hash'] = digest(record)
        path = self._path('requests', request_id)
        if path.exists():
            if self._read(path) != record:
                raise ValueError('request ID reused with different content')
        else:
            self._write(path, record)
        return record

    def receive(self, request_id, validator):
        request = self._read(self._path('requests', request_id))
        unsigned = {k: v for k, v in request.items() if k != 'request_hash'}
        if digest(unsigned) != request['request_hash']:
            raise ValueError('request hash mismatch')
        response_path = self._path('responses', request_id)
        if not response_path.exists():
            return None  # WAITING_TEACHER, not a failure or automatic reply
        response = self._read(response_path)
        required = {'format','request_id','request_hash','role','status','output','teacher'}
        if set(response) != required or response['format'] != 'teacher-response/1.0':
            raise ValueError('invalid response envelope')
        for key in ('request_id','request_hash','role'):
            if response[key] != request[key]:
                raise ValueError('stale/wrong-role teacher response')
        if response['status'] not in {'completed','blocked'}:
            raise ValueError('invalid response status')
        teacher = response['teacher']
        if not isinstance(teacher, dict) or set(teacher) != {'agent','session_id','context_isolated'}:
            raise ValueError('teacher provenance required')
        if teacher['agent'] != 'deepseek-harness' or not isinstance(teacher['session_id'], str) or not teacher['session_id']:
            raise ValueError('teacher identity/session required')
        if type(teacher['context_isolated']) is not bool:
            raise ValueError('invalid context isolation declaration')
        # Self-attestation is not proof. False explicitly quarantines agent/label output.
        if request['role'] in {'agent','label'} and not teacher['context_isolated']:
            raise ValueError('quarantine: teacher session saw private context')
        if response['status'] == 'completed' and validator(copy.deepcopy(request), copy.deepcopy(response['output'])) is not True:
            raise ValueError('teacher output failed independent validation')
        receipt = {'format':'teacher-receipt/1.0','request_hash':request['request_hash'],
                   'response_hash':digest(response),'response':response,'review_status':'PENDING'}
        accepted_path = self._path('accepted', request_id)
        if accepted_path.exists():
            if self._read(accepted_path) != receipt:
                raise ValueError('response changed after import')
        else:
            self._write(accepted_path, receipt)
        return receipt
