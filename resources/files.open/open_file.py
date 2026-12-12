from resources._support import path_arg, failure
from resources._launch import launch


def run(arguments, context):
    try:
        path = path_arg(arguments['path'], context)
        if not path.is_file():
            return failure('not a file')
        # Documents only: executing programs belongs to proc.run/confirmation.
        if path.suffix.lower() in {'.exe', '.com', '.bat', '.cmd', '.ps1', '.msi', '.vbs', '.js', '.lnk', '.url', '.scr'}:
            return failure('executable content requires proc.run confirmation')
        return launch(str(path), arguments.get('application'), context)
    except (OSError, ValueError) as exc:
        return failure(str(exc))
