"""Unicode clipboard: clipboard chỉ truyền nội bộ, không cloud."""
import os
import tkinter
from resources._support import fake, failure, success


def _operation(arguments, context, write):
    if fake(context):
        path = context.data_dir / 'clipboard-test.txt'
        if write:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(arguments['text'], encoding='utf-8')
        text = path.read_text(encoding='utf-8') if path.exists() else ''
        return success({'text': text}, verified=(text == arguments['text']) if write else None, method='readback')
    if os.name != 'nt':
        return failure('Windows clipboard required')
    root = None
    try:
        root = tkinter.Tk(); root.withdraw()
        if write:
            root.clipboard_clear(); root.clipboard_append(arguments['text']); root.update()
        text = root.clipboard_get()
        return success({'text': text}, verified=(text == arguments['text']) if write else None, method='readback')
    except tkinter.TclError as exc:
        return failure(str(exc))
    finally:
        if root is not None:
            root.destroy()


def read(arguments, context):
    return _operation(arguments, context, False)


def write(arguments, context):
    return _operation(arguments, context, True)
