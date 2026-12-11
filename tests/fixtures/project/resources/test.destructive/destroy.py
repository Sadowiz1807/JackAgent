from __future__ import annotations


def _target(context, relative: str):
    base = (context.data_dir / "test_files").resolve()
    target = (base / relative).resolve()
    if base not in target.parents and target != base:
        raise ValueError("path escapes fixture data directory")
    return target


def run(arguments, context):
    target = _target(context, arguments["path"])
    existed = target.exists()
    if existed:
        target.unlink()
    return {
        "status": "succeeded",
        "data": {"path": arguments["path"], "deleted": existed or not target.exists()},
        "verification": {
            "status": "verified" if not target.exists() else "failed",
            "method": "readback",
        },
    }
