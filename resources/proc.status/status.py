import psutil
from resources._support import fake, success, failure


def run(arguments, context):
    if fake(context):
        return success({'pid': arguments['pid'], 'running': False, 'name': None, 'executable': None})
    try:
        process = psutil.Process(arguments['pid'])
        return success({'pid': process.pid, 'running': process.is_running(), 'name': process.name(), 'executable': process.exe()})
    except psutil.NoSuchProcess:
        return success({'pid': arguments['pid'], 'running': False, 'name': None, 'executable': None})
    except psutil.Error as exc:
        return failure(str(exc))
