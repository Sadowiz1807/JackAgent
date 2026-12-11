from __future__ import annotations

from datetime import datetime, timezone


def run(arguments, context):
    query = arguments["query"]
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    quote = f"Kết quả fixture cho: {query}"
    return {
        "status": "succeeded",
        "data": {
            "text": quote,
            "results": [{"title": quote, "url": "https://example.test/fixture", "snippet": quote}],
            "citation": {
                "source_ref": "https://example.test/fixture",
                "fetched_at": fetched_at,
                "quote": quote,
            },
        },
    }
