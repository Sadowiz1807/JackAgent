from __future__ import annotations

import json


def run(arguments, context):
    path = context.data_dir / "fixture_volume.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(arguments, ensure_ascii=False), encoding="utf-8")
    readback = json.loads(path.read_text(encoding="utf-8"))
    verified = readback == arguments
    return {
        "status": "succeeded" if verified else "failed",
        "data": {"device_id": arguments["device_id"], "level_pct": arguments["level_pct"]},
        "verification": {"status": "verified" if verified else "failed", "method": "readback"},
    }
