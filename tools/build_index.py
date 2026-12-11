"""Build ``data/compiled/resources.index.json`` from resource manifests."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from runtime.resources import ResourceRegistry  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Index active resources/capabilities")
    parser.add_argument("--project", default=".")
    args = parser.parse_args(argv)
    root = Path(args.project).resolve()
    registry = ResourceRegistry(root, root / "data").load()
    index = {
        "schema_version": "resources.index/1.0",
        "resources": {
            resource_id: {
                "version": resource.manifest["version"],
                "status": resource.manifest["status"],
                "path": resource.manifest["path"],
                "capabilities": list(resource.capabilities),
            }
            for resource_id, resource in sorted(registry.resources.items())
        },
        "capabilities": {
            name: {
                "version": capability["version"],
                "effect": capability["execution"]["effect"],
                "verification": capability["execution"]["verification"],
            }
            for name, capability in sorted(registry.capabilities.items())
        },
    }
    target = root / "data" / "compiled" / "resources.index.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(f"indexed {len(index['resources'])} resource(s) -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
