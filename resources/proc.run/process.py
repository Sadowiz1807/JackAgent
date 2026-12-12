"""Chạy command đã được Harness xác nhận; không tự retry hoặc nâng quyền."""
import os
import shutil
import subprocess
import tempfile
from resources._support import fake, failure, success, path_arg


def run(arguments, context):
    try:
        cwd = path_arg(arguments['cwd'], context)
        if not cwd.is_dir():
            return failure('cwd must be a directory')
        if arguments['mode'] == 'argv':
            command = [arguments['executable'], *arguments['argv']]
        else:
            shell = shutil.which('powershell.exe') if os.name == 'nt' else None
            if shell is None and not fake(context):
                return failure('Windows PowerShell unavailable; no shell fallback')
            command = [shell or 'powershell.exe', '-NoProfile', '-NonInteractive', '-Command', arguments['script']]
        if fake(context):
            return success({'exit_code': 0, 'stdout': '', 'stderr': '', 'truncated': False, 'simulated': True}, verified=True)
        # Temporary files bound memory usage even if a command writes large output.
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            process = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err, shell=False)
            try:
                code = process.wait(timeout=arguments.get('timeout_s', 30))
            except subprocess.TimeoutExpired:
                # Killing the parent does not prove descendants or effects stopped.
                process.kill(); process.wait()
                return {'status': 'unknown', 'error': 'process_timeout_unknown_effect', 'data': {'pid': process.pid}}
            limit = 65536
            out.seek(0); stdout = out.read(limit + 1)
            err.seek(0); stderr = err.read(limit + 1)
        result = success({'exit_code': code, 'stdout': stdout[:limit].decode('utf-8', errors='replace'),
                          'stderr': stderr[:limit].decode('utf-8', errors='replace'),
                          'truncated': len(stdout) > limit or len(stderr) > limit, 'simulated': False}, verified=True)
        # Evidence verifies process exit, never arbitrary user goal or filesystem effects.
        if code != 0:
            result.update(status='failed', error='process_nonzero_exit')
        return result
    except (OSError, ValueError) as exc:
        return failure(str(exc))
