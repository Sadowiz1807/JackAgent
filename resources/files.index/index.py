"""Liệt kê entry trực tiếp trong thư mục; không đọc nội dung nhạy cảm."""
from resources._support import path_arg, success, failure


def run(arguments, context):
    try:
        root = path_arg(arguments['root'], context)
        limit = arguments.get('limit', 100)
        entries = []
        for path in sorted(root.iterdir(), key=lambda p: p.name.casefold()):
            if len(entries) >= limit:
                return success({'entries': entries, 'truncated': True})
            entries.append({'name': path.name, 'path': str(path), 'is_directory': path.is_dir(), 'is_symlink': path.is_symlink()})
        return success({'entries': entries, 'truncated': False})
    except (OSError, ValueError) as exc:
        return failure(str(exc))
