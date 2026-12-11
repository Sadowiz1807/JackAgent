from __future__ import annotations

import json
import subprocess


def _query_windows() -> list[str]:
    command = [
        "powershell",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        "Get-CimInstance Win32_SoundDevice | Select-Object -ExpandProperty Name",
    ]
    completed = subprocess.run(command, capture_output=True, text=True, timeout=6)
    if completed.returncode != 0:
        return []
    return [line.strip() for line in completed.stdout.splitlines() if line.strip()]


def run(arguments, context):
    fake = context.config.get("mode") == "fake"
    if fake:
        devices = [{"device_id": "speaker_main", "label": "Loa chính (fake)"}]
        return {"status": "succeeded", "data": {"devices": devices, "default_id": "speaker_main"}}
    names = _query_windows() or ["Default Output"]
    devices = [{"device_id": "speaker_main", "label": names[0]}]
    for index, name in enumerate(names[1:], start=2):
        devices.append({"device_id": f"speaker_{index}", "label": name})
    return {"status": "succeeded", "data": {"devices": devices, "default_id": "speaker_main"}}
