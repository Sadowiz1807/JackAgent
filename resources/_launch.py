"""Launch thông qua Windows, không coi request accepted là nội dung đã hiển thị."""
import os
import subprocess
from resources._support import fake, failure, success, path_arg


def launch(target, application, context):
    if fake(context):
        return success({'request_sent': True, 'target': target, 'pid': None}, verified=False)
    if os.name != 'nt':
        return failure('Windows launcher required')
    try:
        if application:
            executable = path_arg(application, context)
            if executable.suffix.lower() != '.exe':
                return failure('explicit application must resolve to an executable, not shell script')
            process = subprocess.Popen([str(executable), target], shell=False)
            pid = process.pid
        else:
            os.startfile(target)
            pid = None
        return success({'request_sent': True, 'target': target, 'pid': pid}, verified=False)
    except (OSError, ValueError) as exc:
        return failure(str(exc))
