"""Catalog Windows: App Paths, Start Menu shortcuts và user registration."""
import json
import os
from pathlib import Path
from resources._support import success, failure, fake


def run(arguments, context):
    items = []
    errors = []
    registered = context.data_dir / 'app_catalog.json'
    if registered.exists():
        try:
            rows = json.loads(registered.read_text(encoding='utf-8'))
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get('name'), str) and isinstance(row.get('path'), str):
                    items.append({'name': row['name'], 'path': row['path'], 'source': 'registered'})
        except (ValueError, OSError) as exc:
            return failure(str(exc))
    if os.name == 'nt' and not fake(context):
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
                try:
                    with winreg.OpenKey(hive, r'Software\Microsoft\Windows\CurrentVersion\App Paths', 0, winreg.KEY_READ | view) as key:
                        for i in range(winreg.QueryInfoKey(key)[0]):
                            name = winreg.EnumKey(key, i)
                            try:
                                with winreg.OpenKey(key, name) as sub:
                                    path = winreg.QueryValueEx(sub, None)[0]
                                    items.append({'name': name, 'path': str(path).strip('"'), 'source': 'app_paths'})
                            except OSError:
                                continue
                except OSError:
                    continue
        for env in ('APPDATA', 'PROGRAMDATA'):
            base = os.environ.get(env)
            if base:
                root = Path(base) / 'Microsoft/Windows/Start Menu/Programs'
                for path in root.rglob('*.lnk'):
                    items.append({'name': path.stem, 'path': str(path), 'source': 'start_menu'})
    query = arguments.get('query', '').casefold()
    unique = {(i['path'].casefold(), i['name'].casefold()): i for i in items if query in i['name'].casefold()}
    rows = sorted(unique.values(), key=lambda i: (i['name'].casefold(), i['path'].casefold()))
    limit = arguments.get('limit', 50)
    return success({'applications': rows[:limit], 'truncated': len(rows) > limit, 'errors': errors})
