from __future__ import annotations


def run(arguments, context):
    return {
        "status": "succeeded",
        "data": {
            "devices": [{"device_id": "speaker_main", "label": "Loa chính"}],
            "default_id": "speaker_main",
        },
    }
