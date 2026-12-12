import os
import subprocess
import psutil
from resources._support import path_arg, fake, failure, success


def run(arguments, context):
    if fake(context):
        return success({'request_sent': True, 'pid': None, 'running': False}, verified=False)
    try:
        path = path_arg(arguments['application'], context)
        if os.name != 'nt' or path.suffix.lower() not in {'.exe', '.lnk'}:
            return failure('expected Windows application or Start Menu shortcut')
        if path.suffix.lower() == '.lnk':
            os.startfile(str(path))
            return success({'request_sent': True, 'pid': None, 'running': False}, verified=False)
        process = subprocess.Popen([str(path)], shell=False)
        try:
            running = psutil.Process(process.pid).is_running()
        except psutil.Error:
            running = False
        return success({'request_sent': True, 'pid': process.pid, 'running': running}, verified=running)
    except (OSError, ValueError) as exc:
        return failure(str(exc))
