"""Promote draft skills to ``validated`` — the user/CI review gate (AG-7, SC1).

The coding agent must never promote skills itself.  This CLI requires an
explicit ``--yes`` and records which skill files it changed.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def promote(skill_file: Path) -> bool:
    text = skill_file.read_text(encoding="utf-8")
    if not re.search(r"^status:\s*draft\s*$", text, re.MULTILINE):
        return False
    updated = re.sub(r"^status:\s*draft\s*$", "status: validated", text, count=1, flags=re.MULTILINE)
    updated = re.sub(r"^version:\s*([0-9]+\.[0-9]+)\.[0-9]+\s*$", lambda m: f"version: {m.group(1)}.1", updated, count=1, flags=re.MULTILINE)
    skill_file.write_text(updated, encoding="utf-8")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Promote draft skills after user review (AG-7)")
    parser.add_argument("--project", default=".")
    parser.add_argument("--skill", action="append", default=None, help="skill_id (repeatable); default: all drafts")
    parser.add_argument("--yes", action="store_true", help="confirm the user has reviewed the skills")
    args = parser.parse_args(argv)
    if not args.yes:
        print("Refusing to promote without --yes (AG-7: only user/CI may set validated).", file=sys.stderr)
        return 2
    root = Path(args.project) / "skills"
    changed = []
    for skill_file in sorted(root.glob("*/SKILL.md")):
        if skill_file.parent.name.startswith("_"):
            continue
        if args.skill and skill_file.parent.name not in args.skill:
            continue
        if promote(skill_file):
            changed.append(skill_file.parent.name)
    if not changed:
        print("No draft skills matched.")
        return 0
    print("Promoted: " + ", ".join(changed))
    print("Next: python tools/compile_skills.py --project <dir>")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
