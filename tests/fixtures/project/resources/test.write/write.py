from __future__ import annotations


def _target(context, relative: str):
    base = (context.data_dir / "test_files").resolve()
    target = (base / relative).resolve()
    if base not in target.parents and target != base:
        raise ValueError("path escapes fixture data directory")
    return target


def run(arguments, context):
    target = _target(context, arguments["path"])
    target.parent.mkdir(parents=True, exist_ok=True)
    content = arguments["content"]
    target.write_text(content, encoding="utf-8")
    readback = target.read_text(encoding="utf-8")
    verification = {
        "status": "verified" if readback == content else "failed",
        "method": "readback",
    }
    return {
        "status": "succeeded" if readback == content else "failed",
        "data": {"path": arguments["path"], "bytes": len(content.encode("utf-8"))},
        "verification": verification,
    }
