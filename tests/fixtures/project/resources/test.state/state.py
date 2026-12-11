from __future__ import annotations

import platform


def run(arguments, context):
    return {"status": "succeeded", "data": {"status": "ok", "platform": platform.system()}}
