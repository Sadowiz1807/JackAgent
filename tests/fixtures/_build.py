"""Generate the JSON manifests for the test fixture project.

The fixture project is *test data*: skill statuses are ``validated`` so the
Harness bootstrap gate (E8) can be exercised without touching the real project
skills, which stay ``draft`` until a user/CI promotes them.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "project"

RESOURCES = {
    "test.echo": {
        "kind": "action",
        "lock_keys": ["test.echo"],
        "data_sources": [],
        "network": False,
        "effect": "read",
        "verification": "none",
        "idempotency": "natural",
        "capability": "test.echo",
        "description": "Trả lại văn bản đã nhận (fixture read-only).",
        "input": {"text": {"type": "string"}},
        "required": ["text"],
        "output": {"text": {"type": "string"}, "length": {"type": "integer"}},
        "entrypoint": "echo:run",
    },
    "test.state": {
        "kind": "data",
        "lock_keys": ["test.state"],
        "data_sources": ["os"],
        "network": False,
        "effect": "read",
        "verification": "none",
        "idempotency": "natural",
        "capability": "test.read_state",
        "description": "Đọc trạng thái giả lập của máy (fixture).",
        "input": {},
        "required": [],
        "output": {"status": {"type": "string"}, "platform": {"type": "string"}},
        "entrypoint": "state:run",
    },
    "test.write": {
        "kind": "action",
        "lock_keys": ["test.file/{path}"],
        "data_sources": [],
        "network": False,
        "effect": "write",
        "verification": "readback",
        "idempotency": "keyed",
        "capability": "test.write",
        "description": "Ghi file trong data/test_files và đọc lại (fixture write).",
        "input": {"path": {"type": "string"}, "content": {"type": "string"}},
        "required": ["path", "content"],
        "output": {"path": {"type": "string"}, "bytes": {"type": "integer"}},
        "entrypoint": "write:run",
    },
    "test.destructive": {
        "kind": "action",
        "lock_keys": ["test.destructive/{path}"],
        "data_sources": [],
        "network": False,
        "effect": "destructive",
        "verification": "readback",
        "idempotency": "none",
        "capability": "test.destructive",
        "description": "Xoá một file fixture; cần confirmation.",
        "input": {"path": {"type": "string"}},
        "required": ["path"],
        "output": {"path": {"type": "string"}, "deleted": {"type": "boolean"}},
        "entrypoint": "destroy:run",
    },
    "test.slow_a": {
        "kind": "action",
        "lock_keys": ["test.slow_a"],
        "data_sources": [],
        "network": False,
        "effect": "read",
        "verification": "none",
        "idempotency": "natural",
        "capability": "test.slow_a",
        "description": "Tác vụ chậm A dùng cho test khoá.",
        "input": {},
        "required": [],
        "output": {"slept": {"type": "number"}},
        "entrypoint": "slow:run_a",
    },
    "test.slow_b": {
        "kind": "action",
        "lock_keys": ["test.slow_b"],
        "data_sources": [],
        "network": False,
        "effect": "read",
        "verification": "none",
        "idempotency": "natural",
        "capability": "test.slow_b",
        "description": "Tác vụ chậm B dùng cho test khoá.",
        "input": {},
        "required": [],
        "output": {"slept": {"type": "number"}},
        "entrypoint": "slow:run_b",
    },
    "test.search": {
        "kind": "data",
        "lock_keys": ["net.http"],
        "data_sources": ["web"],
        "network": True,
        "effect": "read",
        "verification": "none",
        "idempotency": "natural",
        "capability": "test.web_search",
        "description": "Tìm kiếm giả lập (fixture research read-only).",
        "input": {"query": {"type": "string"}},
        "required": ["query"],
        "output": {"text": {"type": "string"}, "results": {"type": "array"}, "citation": {"type": "object"}},
        "entrypoint": "search:run",
    },
    "test.devices": {
        "kind": "data",
        "lock_keys": ["audio.output"],
        "data_sources": ["os"],
        "network": False,
        "effect": "read",
        "verification": "none",
        "idempotency": "natural",
        "capability": "audio.list_outputs",
        "description": "Liệt kê thiết bị âm lượng fixture.",
        "input": {},
        "required": [],
        "output": {"devices": {"type": "array"}, "default_id": {"type": "string"}},
        "entrypoint": "devices:run",
    },
    "test.volume": {
        "kind": "action",
        "lock_keys": ["audio.output/{device_id}"],
        "data_sources": [],
        "network": False,
        "effect": "write",
        "verification": "readback",
        "idempotency": "keyed",
        "capability": "audio.set_volume",
        "description": "Đặt âm lượng thiết bị fixture và đọc lại.",
        "input": {
            "device_id": {"type": "string"},
            "level_pct": {"type": "integer", "minimum": 0, "maximum": 100},
        },
        "required": ["device_id", "level_pct"],
        "output": {"device_id": {"type": "string"}, "level_pct": {"type": "integer"}},
        "entrypoint": "volume:run",
    },
}


def main() -> None:
    for resource_id, spec in RESOURCES.items():
        directory = ROOT / "resources" / resource_id
        directory.mkdir(parents=True, exist_ok=True)
        manifest = {
            "resource_id": resource_id,
            "path": f"resources/{resource_id}/",
            "version": "1.0.0",
            "kind": spec["kind"],
            "status": "active",
            "provides": [{"capability": spec["capability"], "version": "1.0.0"}],
            "requires": [],
            "lock_keys": spec["lock_keys"],
            "data_sources": spec["data_sources"],
            "permission_scope": [],
            "network": spec["network"],
            "cache": (
                {"enabled": True, "ttl_s": 86400, "max_bytes": 20971520, "dir": "data/cache/web/"}
                if spec["network"]
                else None
            ),
            "model_ref": None,
            "owner": "tests",
        }
        capability = {
            "name": spec["capability"],
            "version": "1.0.0",
            "description": spec["description"],
            "input_schema": {
                "type": "object",
                "properties": spec["input"],
                "required": spec["required"],
                "additionalProperties": False,
            },
            "output_schema": {
                "type": "object",
                "properties": spec["output"],
                "required": list(spec["output"]),
                "additionalProperties": False,
            },
            "execution": {
                "effect": spec["effect"],
                "requires_confirmation": spec["effect"] in {"destructive", "external"},
                "permission_scope": ["fixture"],
                "resource_templates": spec["lock_keys"],
                "idempotency": spec["idempotency"],
                "timeout_ms": 5000,
                "retry": {"policy": "none", "max_attempts": 1},
                "cancellation": "before_dispatch",
                "verification": spec["verification"],
            },
            "executor_binding": {"resource_id": resource_id, "entrypoint": spec["entrypoint"]},
        }
        (directory / "resource.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        (directory / "capabilities.json").write_text(json.dumps([capability], ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
