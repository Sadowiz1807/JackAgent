"""Tiện ích executor; không import Harness hoặc cấp quyền thay Harness."""
from pathlib import Path


def success(data, verified=None, method='output_assert'):
    result = {'status': 'succeeded', 'data': data}
    if verified is not None:
        result['verification'] = {'status': 'verified' if verified else 'unknown', 'method': method}
    return result


def failure(message):
    return {'status': 'failed', 'error': f'tool_failed:{message}', 'data': {}}


def path_arg(value, context):
    # Runtime paths are parameters, not hardcoded deployment paths.
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path(context.project_root) / path
    return path.resolve(strict=True)


def fake(context):
    return context.config.get('mode') == 'fake'
