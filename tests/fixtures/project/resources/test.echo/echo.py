from __future__ import annotations


def run(arguments, context):
    text = arguments["text"]
    return {"status": "succeeded", "data": {"text": text, "length": len(text)}}
