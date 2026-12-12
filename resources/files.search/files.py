"""Tìm file có giới hạn; không theo symlink hoặc chạy nội dung file."""
import os
from resources._support import path_arg, success, failure


def run(arguments, context):
    try:
        root = path_arg(arguments['root'], context)
        if not root.is_dir():
            return failure('root must be a directory')
        query = arguments.get('query', '').casefold()
        limit = arguments.get('limit', 50)
        scan_limit = arguments.get('scan_limit', 10000)
        found, errors, scanned = [], [], 0
        def onerror(exc):
            errors.append(str(exc))
        for directory, dirs, names in os.walk(root, followlinks=False, onerror=onerror):
            dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(directory, d)))
            for name in sorted(names):
                scanned += 1
                if query in name.casefold():
                    found.append({'name': name, 'path': os.path.join(directory, name)})
                if len(found) >= limit or scanned >= scan_limit:
                    return success({'files': found, 'truncated': True, 'scanned': scanned, 'errors': errors[:20]})
        return success({'files': found, 'truncated': bool(errors), 'scanned': scanned, 'errors': errors[:20]})
    except (OSError, ValueError) as exc:
        return failure(str(exc))
