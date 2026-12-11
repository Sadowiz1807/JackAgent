"""Pre-flight check: compile skills, build the registry, verify bootstrap gate.

Usage:
    python tools/check_project.py --project .
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from runtime.config import load_config  # noqa: E402
from runtime.errors import HarnessError  # noqa: E402
from runtime.registry import Registry  # noqa: E402
from tools.compile_skills import compile_project  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify the compiled registry and bootstrap gate")
    parser.add_argument("--project", default=".")
    parser.add_argument("--config", default="configs/runtime.json")
    args = parser.parse_args(argv)
    root = Path(args.project).resolve()
    config = load_config(Path(args.config) if Path(args.config).exists() else None, root)
    skills, registry = compile_project(root)
    print(f"registry_version: {registry.version}")
    print(f"model_version:    {config['model']['model_version']}")
    print("skills:")
    for skill_id, skill in sorted(skills.skills.items()):
        print(f"  {skill_id} v{skill.data['version']} {skill.status}")
    try:
        skills.bootstrap_ok()
    except HarnessError as exc:
        print(f"bootstrap: BLOCKED — {exc.message}")
        print("next: review draft skills, then run:")
        print("  python tools/approve_skills.py --project . --skill system.state.report --yes")
        print("  python tools/compile_skills.py --project .")
        return 1
    print("bootstrap: OK (system.state.report validated)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
