"""Compile ``skills/*/SKILL.md`` into a runtime registry (build step, E5).

Usage:
    python tools/compile_skills.py --project <dir> [--output <dir>]

The compiler is deterministic: two runs over the same sources produce the same
content hashes and registry version.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from runtime.registry import Registry  # noqa: E402
from runtime.resources import ResourceRegistry  # noqa: E402
from runtime.skills import SkillCompiler, SkillRegistry  # noqa: E402


def compile_project(project_root: Path, output: Path | None = None) -> tuple[SkillRegistry, Registry]:
    project_root = project_root.resolve()
    resources = ResourceRegistry(project_root, project_root / "data").load()
    compiler = SkillCompiler(resources)
    skills_dir = project_root / "skills"
    if not skills_dir.exists():
        raise SystemExit(f"skills directory missing: {skills_dir}")
    compiled = []
    for directory in sorted(skills_dir.iterdir()):
        if not directory.is_dir() or directory.name.startswith(("_", ".")):
            continue
        skill_file = directory / "SKILL.md"
        if not skill_file.exists():
            raise SystemExit(f"missing {skill_file}")
        compiled.append(compiler.compile_file(skill_file))
    skills = SkillRegistry(compiled)
    target = output or (project_root / "data" / "compiled" / "skills")
    skills.dump(target)
    registry = Registry(resources, skills)
    index = {
        "schema_version": "resources.index/1.0",
        "registry_version": registry.version,
        "resources": {
            resource_id: {
                "version": resource.manifest["version"],
                "status": resource.manifest["status"],
                "path": resource.manifest["path"],
                "capabilities": list(resource.capabilities),
            }
            for resource_id, resource in sorted(resources.resources.items())
        },
    }
    (target.parent / "resources.index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    return skills, registry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compile project skills into a runtime registry")
    parser.add_argument("--project", default=".", help="project root (relative paths only)")
    parser.add_argument("--output", default=None, help="output directory for compiled skills")
    args = parser.parse_args(argv)
    project = Path(args.project)
    if project.is_absolute():
        print("warning: --project is an absolute path; project files must stay project-relative", file=sys.stderr)
    skills, registry = compile_project(project, Path(args.output) if args.output else None)
    print(f"compiled {len(skills.skills)} skill(s); registry_version={registry.version}")
    for skill_id, skill in sorted(skills.skills.items()):
        print(f"  {skill_id} v{skill.data['version']} {skill.status} {skill.content_hash[:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
