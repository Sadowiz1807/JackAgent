from __future__ import annotations

import time


def _sleep():
    start = time.monotonic()
    time.sleep(0.2)
    return round(time.monotonic() - start, 3)


def run_a(arguments, context):
    return {"status": "succeeded", "data": {"slept": _sleep()}}


def run_b(arguments, context):
    return {"status": "succeeded", "data": {"slept": _sleep()}}
