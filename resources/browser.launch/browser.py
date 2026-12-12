from urllib.parse import urlsplit
from resources._launch import launch
from resources._support import failure


def run(arguments, context):
    url = arguments['url']
    parsed = urlsplit(url)
    if parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username or parsed.password:
        return failure('only HTTP(S) URLs without embedded credentials are allowed')
    # Browser path must be grounded from app catalog or explicit user input.
    # Never silently switch browser on failure.
    return launch(url, arguments.get('browser_path'), context)
