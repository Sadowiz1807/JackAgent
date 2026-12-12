"""Skill compiler and registry (SKILL.md §5–§8).

Source of truth is Markdown: YAML front-matter plus the ``## Flow`` table.
Compilation is a *build* step; runtime only reads compiled artifacts and their
hashes.  Only ``validated`` skills are projected into ``root-step/2.0``.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from contracts.serialize import serialize_canonical
from contracts.schema import validate_schema
from runtime.errors import error
from runtime.resources import ResourceRegistry

__all__ = ["SkillCompiler", "SkillRegistry", "CompiledSkill"]

_NAMESPACES = {"system", "ops", "research"}
_REQUIRED_FRONT_MATTER = {
    "skill_id",
    "version",
    "kind",
    "status",
    "allowed_resources",
    "resource_scope",
    "trigger",
    "variables",
    "completion_checks",
    "failure_modes",
    "provenance",
}
_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[\\/]|/|\\\\)")
_FLOW_COLUMNS = ["#", "step_id", "capability", "args", "depends_on", "on_failure"]


@dataclass
class CompiledSkill:
    data: dict[str, Any]

    @property
    def skill_id(self) -> str:
        return self.data["skill_id"]

    @property
    def content_hash(self) -> str:
        return self.data["content_hash"]

    @property
    def status(self) -> str:
        return self.data["status"]

    @property
    def kind(self) -> str:
        return self.data["kind"]

    def projection(self) -> dict[str, Any]:
        data = self.data
        projection = {
            "skill_id": data["skill_id"],
            "version": data["version"],
            "kind": data["kind"],
            "status": data["status"],
            "trigger": data["trigger"],
            "variables": data["variables"],
            "steps": [] if data["kind"] == "advisory" else data["steps"],
            "completion_checks": data["completion_checks"],
            "allowed_capabilities": [] if data["kind"] == "advisory" else data["allowed_capabilities"],
        }
        if data.get("flow_variants"):
            projection["flow_variants"] = data["flow_variants"]
        return projection


class SkillCompiler:
    def __init__(self, resources: ResourceRegistry) -> None:
        self.resources = resources

    # ------------------------------------------------------------------
    def compile_file(self, path: Path) -> CompiledSkill:
        text = path.read_text(encoding="utf-8")
        front_matter, body = _split_front_matter(text)
        try:
            meta = yaml.safe_load(front_matter)
        except yaml.YAMLError as exc:
            raise error("skill_invalid", f"{path.parent.name}: invalid YAML front-matter: {exc}") from exc
        if not isinstance(meta, dict):
            raise error("skill_invalid", f"{path.parent.name}: front-matter must be a mapping")

        skill_id = str(meta.get("skill_id", ""))
        self._validate_identity(skill_id, path.parent.name)
        missing = _REQUIRED_FRONT_MATTER.difference(meta)
        if missing:
            raise error("skill_invalid", f"{skill_id}: missing front-matter field(s) {sorted(missing)}")
        self._validate_version(meta, skill_id)
        self._validate_status(meta, skill_id)
        self._validate_trigger(meta, skill_id)
        self._validate_variables(meta, skill_id)

        allowed = meta["allowed_resources"]
        if not isinstance(allowed, list):
            raise error("skill_invalid", f"{skill_id}: allowed_resources must be a list")
        variants = meta.get("flow_variants", [])
        if meta["kind"] == "advisory":
            if variants:
                raise error("skill_invalid", "advisory cannot have flow variants")
            if allowed:
                raise error("skill_invalid", f"{skill_id}: advisory skill cannot declare resources")
            if meta["completion_checks"]:
                raise error("skill_invalid", f"{skill_id}: advisory skill cannot declare completion checks")
            if "decision_type" not in meta:
                raise error("skill_invalid", f"{skill_id}: advisory skill requires decision_type")
            if _flow_rows(body):
                raise error("skill_invalid", f"{skill_id}: advisory skill cannot have a Flow table")
            steps: list[dict[str, Any]] = []
            allowed_capabilities: list[str] = []
        else:
            steps = _parse_flow(body, skill_id)
            if not steps and not variants:
                raise error("skill_invalid", f"{skill_id}: executable skill requires Flow or variants")
            if steps and variants:
                raise error("skill_invalid", "Flow and flow_variants are mutually exclusive")
            allowed_capabilities = self._resolve_resources(skill_id, allowed, meta["resource_scope"])
            self._validate_flow(skill_id, steps, allowed_capabilities, meta["variables"])
            if variants:
                seen_ids, seen_values = set(), set()
                discriminator = None
                declared = {v['name'] for v in meta['variables']}
                for variant in variants:
                    when = variant.get('when', {})
                    variable, value = when.get('variable'), when.get('equals')
                    if variable not in declared or not isinstance(value, str):
                        raise error('skill_invalid', 'variant condition must use a declared variable and string value')
                    if discriminator is not None and discriminator != variable:
                        raise error('skill_invalid', 'variants must share one discriminator')
                    discriminator = variable
                    if variant.get('variant_id') in seen_ids or value in seen_values:
                        raise error('skill_invalid', 'ambiguous duplicate flow variant')
                    seen_ids.add(variant.get('variant_id')); seen_values.add(value)
                    self._validate_flow(skill_id, variant.get('steps', []), allowed_capabilities, meta['variables'])
            self._validate_completion_checks(skill_id, meta["completion_checks"], allowed_capabilities)
            self._validate_effect_purity(skill_id, allowed_capabilities, meta["resource_scope"])
            self._validate_scope(meta["resource_scope"], skill_id)

        compiled: dict[str, Any] = {
            "schema_version": "skill-compiled/1.0",
            "skill_id": skill_id,
            "version": meta["version"],
            "kind": meta["kind"],
            "status": meta["status"],
            "trigger": meta["trigger"],
            "variables": meta["variables"],
            "steps": steps,
            "completion_checks": meta["completion_checks"],
            "allowed_capabilities": sorted(allowed_capabilities),
            "content_hash": "",
        }
        if variants:
            compiled['schema_version'] = 'skill-compiled/1.1'
            compiled['flow_variants'] = variants
        digest = hashlib.sha256()
        digest.update(serialize_canonical(compiled).encode("utf-8"))
        digest.update(b"\n")
        digest.update(text.encode("utf-8"))
        compiled["content_hash"] = digest.hexdigest()
        validate_schema(compiled, 'skill-compiled-1.1' if variants else 'skill-compiled-1.0')
        return CompiledSkill(compiled)

    # ------------------------------------------------------------------
    def _validate_identity(self, skill_id: str, directory_name: str) -> None:
        if not skill_id:
            raise error("skill_invalid", "skill_id is empty")
        if skill_id != directory_name:
            raise error("skill_invalid", f"directory {directory_name} does not match skill_id {skill_id} (S2)")
        if skill_id == "skill_created":
            return
        parts = skill_id.split(".")
        if len(parts) != 3 or parts[0] not in _NAMESPACES:
            raise error("skill_invalid", f"{skill_id}: namespace must be system./ops./research. with 3 levels (NS1–NS2)")
        if not all(re.match(r"^[a-z][a-z0-9_]*$", part) for part in parts):
            raise error("skill_invalid", f"{skill_id}: invalid namespace segment")

    def _validate_version(self, meta: Mapping[str, Any], skill_id: str) -> None:
        if not re.match(r"^[0-9]+\.[0-9]+\.[0-9]+$", str(meta["version"])):
            raise error("skill_invalid", f"{skill_id}: version must be semver (S3)")

    def _validate_status(self, meta: Mapping[str, Any], skill_id: str) -> None:
        if meta["status"] not in {"draft", "validated", "deprecated"}:
            raise error("skill_invalid", f"{skill_id}: invalid status {meta['status']}")
        if meta["kind"] not in {"executable", "advisory"}:
            raise error("skill_invalid", f"{skill_id}: invalid kind {meta['kind']}")

    def _validate_trigger(self, meta: Mapping[str, Any], skill_id: str) -> None:
        trigger = meta["trigger"]
        if not isinstance(trigger, dict) or not trigger.get("description"):
            raise error("skill_invalid", f"{skill_id}: trigger.description required")
        examples = trigger.get("examples") or []
        if not isinstance(examples, list) or len(examples) < 3:
            raise error("skill_invalid", f"{skill_id}: trigger.examples needs at least 3 examples")

    def _validate_variables(self, meta: Mapping[str, Any], skill_id: str) -> None:
        variables = meta["variables"]
        if not isinstance(variables, list):
            raise error("skill_invalid", f"{skill_id}: variables must be a list")
        names: set[str] = set()
        for variable in variables:
            if not isinstance(variable, dict) or {"name", "type", "required", "resolution"} - set(variable):
                raise error("skill_invalid", f"{skill_id}: variable requires name/type/required/resolution")
            if variable["name"] in names:
                raise error("skill_invalid", f"{skill_id}: duplicate variable {variable['name']}")
            names.add(variable["name"])

    def _resolve_resources(
        self,
        skill_id: str,
        allowed: Iterable[Mapping[str, Any]],
        resource_scope: Iterable[str],
    ) -> list[str]:
        capabilities: list[str] = []
        lock_keys: set[str] = set()
        for entry in allowed:
            if not isinstance(entry, dict) or set(entry) != {"id", "path"}:
                raise error("skill_invalid", f"{skill_id}: allowed_resources entries are {{id, path}}")
            resource_id = entry["id"]
            path = str(entry["path"])
            if _ABSOLUTE.match(path) or path.startswith("~") or "%" in path or "$" in path:
                raise error("skill_invalid", f"{skill_id}: absolute machine path forbidden (P2/S17)")
            resource = self.resources.resources.get(resource_id)
            if resource is None:
                raise error("skill_invalid", f"{skill_id}: resource {resource_id} does not exist (S5)")
            if resource.manifest["status"] != "active":
                raise error("skill_invalid", f"{skill_id}: resource {resource_id} is not active (S5)")
            if path != resource.manifest["path"]:
                raise error("skill_invalid", f"{skill_id}: path for {resource_id} must be {resource.manifest['path']} (P3)")
            for capability in resource.capabilities:
                if capability not in capabilities:
                    capabilities.append(capability)
            lock_keys.update(resource.manifest["lock_keys"])
        if set(resource_scope) != lock_keys:
            raise error("skill_invalid", f"{skill_id}: resource_scope must equal union of lock_keys (S13)")
        return capabilities

    def _validate_scope(self, resource_scope: Iterable[str], skill_id: str) -> None:
        for key in resource_scope:
            if str(key).startswith(("/", "C:\\", "~")):
                raise error("skill_invalid", f"{skill_id}: resource_scope must be a lock key, not a path")

    def _validate_flow(
        self,
        skill_id: str,
        steps: list[dict[str, Any]],
        allowed_capabilities: list[str],
        variables: list[Mapping[str, Any]],
    ) -> None:
        declared = {variable["name"] for variable in variables}
        step_ids = {step["step_id"] for step in steps}
        for step in steps:
            if step["capability"] not in allowed_capabilities:
                raise error("skill_invalid", f"{skill_id}: capability {step['capability']} outside allowlist (S4)")
            for dependency in step["depends_on"]:
                if dependency not in step_ids:
                    raise error("skill_invalid", f"{skill_id}: unknown depends_on {dependency}")
            for value in _iter_arg_values(step["args"]):
                for variable in re.findall(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", str(value)):
                    if variable not in declared:
                        raise error("skill_invalid", f"{skill_id}: undeclared variable {{{variable}}} (S11)")
            if step["on_failure"] not in {"abort", "ask_user", "continue"}:
                raise error("skill_invalid", f"{skill_id}: invalid on_failure {step['on_failure']}")

    def _validate_completion_checks(
        self,
        skill_id: str,
        checks: list[Mapping[str, Any]],
        allowed_capabilities: list[str],
    ) -> None:
        for check in checks:
            if {"check_id", "kind", "expr"} - set(check):
                raise error("skill_invalid", f"{skill_id}: completion check requires check_id/kind/expr")
            if check["kind"] not in {"readback", "state_assert", "output_assert"}:
                raise error("skill_invalid", f"{skill_id}: invalid completion check kind")
            effect = self.resources.capability(check["expr"].split("(")[0]) if check["expr"].split("(")[0] in self.resources.capabilities else None
            if effect is not None and effect["execution"]["effect"] != "read":
                raise error("skill_invalid", f"{skill_id}: completion checks must use read capabilities (S6)")

    def _validate_effect_purity(self, skill_id: str, capabilities: list[str], scope: Iterable[str]) -> None:
        effects = {self.resources.capability(name)["execution"]["effect"] for name in capabilities}
        read_only = effects <= {"read"}
        write_only = effects <= {"write", "external", "destructive"}
        if not (read_only or write_only) or not effects:
            raise error("skill_invalid", f"{skill_id}: one skill must be read-only or write/external, not both (S19)")
        if skill_id.startswith("research."):
            for name in capabilities:
                capability = self.resources.capability(name)
                if capability["execution"]["effect"] != "read":
                    raise error("skill_invalid", f"{skill_id}: research skills are read-only (S16)")
                resource = self.resources.resource_for_capability(name)
                if not resource.manifest["network"]:
                    raise error("skill_invalid", f"{skill_id}: research resource {resource.resource_id} must be network (S16)")


def validate_variant_call(skill: Mapping[str, Any], call: Mapping[str, Any]) -> None:
    """Chỉ nhận một biến thể khớp discriminator và hình dạng arguments."""
    variants = skill.get('flow_variants', [])
    if not variants:
        return
    arguments = call.get('arguments', {})
    matches = [v for v in variants if arguments.get(v['when']['variable']) == v['when']['equals']]
    if len(matches) != 1:
        raise error('argument_invalid', 'call must select exactly one flow variant')
    candidates = [s for s in matches[0]['steps'] if s['capability'] == call['name']]
    for step in candidates:
        if set(step['args']) != set(arguments):
            continue
        literals_match = all(
            isinstance(value, str) and re.fullmatch(r'\{[A-Za-z_][A-Za-z0-9_]*\}', value)
            or arguments[key] == value
            for key, value in step['args'].items()
        )
        if literals_match:
            return
    raise error('argument_invalid', 'call arguments do not match the selected flow variant')


class SkillRegistry:
    def __init__(self, compiled: list[CompiledSkill | Mapping[str, Any]]) -> None:
        self.skills: dict[str, CompiledSkill] = {}
        for item in compiled:
            if isinstance(item, CompiledSkill):
                skill = item
            else:
                validate_schema(item, 'skill-compiled-1.1' if item.get('schema_version') == 'skill-compiled/1.1' else 'skill-compiled-1.0')
                skill = CompiledSkill(dict(item))
            if skill.skill_id in self.skills:
                raise error("skill_invalid", f"duplicate skill {skill.skill_id}")
            self.skills[skill.skill_id] = skill

    @classmethod
    def load_compiled(cls, path: str | Path) -> "SkillRegistry":
        directory = Path(path)
        if not directory.exists():
            raise error("skill_invalid", f"compiled skill registry missing: {directory} (E5)")
        compiled = []
        import json

        index_path = directory / "index.json"
        index = None
        if index_path.exists():
            with index_path.open("r", encoding="utf-8") as handle:
                index = json.load(handle).get("skills", {})
        for file in sorted(directory.glob("*.json")):
            if file.name == "index.json":
                continue
            with file.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
            if index is not None:
                expected = index.get(data.get("skill_id"))
                if expected is None or expected != data.get("content_hash"):
                    raise error("skill_invalid", f"compiled hash mismatch for {file.name} (E5/T26)")
            compiled.append(data)
        if not compiled:
            raise error("skill_invalid", "compiled skill registry is empty")
        return cls(compiled)

    def dump(self, directory: str | Path) -> None:
        import json

        target = Path(directory)
        target.mkdir(parents=True, exist_ok=True)
        for skill in self.skills.values():
            (target / f"{skill.skill_id}.json").write_text(
                json.dumps(skill.data, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
            )
        (target / "index.json").write_text(
            json.dumps(
                {
                    "schema_version": "skill-registry/1.0",
                    "skills": {skill_id: skill.content_hash for skill_id, skill in sorted(self.skills.items())},
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )

    def bootstrap_ok(self) -> None:
        report = self.skills.get("system.state.report")
        if report is None or report.status != "validated":
            raise error("skill_invalid", "system.state.report must exist and be validated (E8)")

    def validated(self) -> list[CompiledSkill]:
        return [skill for skill in self.skills.values() if skill.status == "validated"]

    def get(self, skill_id: str) -> CompiledSkill:
        skill = self.skills.get(skill_id)
        if skill is None:
            raise error("schema_invalid", f"skill {skill_id} not in snapshot")
        return skill

    def project(self, query: str = "", *, top_k: int = 5) -> list[dict[str, Any]]:
        validated = self.validated()
        if query:
            words = {word for word in re.split(r"\W+", query.lower()) if word}
            scored = []
            for skill in validated:
                haystack = (skill.data["trigger"]["description"] + " " + " ".join(skill.data["trigger"]["examples"])).lower()
                score = sum(1 for word in words if word in haystack)
                scored.append((score, skill.skill_id, skill))
            scored.sort(key=lambda item: (-item[0], item[1]))
            validated = [skill for _score, _sid, skill in scored][:top_k]
        else:
            validated = validated[:top_k]
        return [skill.projection() for skill in validated]

    def by_capability(self, capability_name: str) -> list[CompiledSkill]:
        return [
            skill
            for skill in self.validated()
            if skill.kind == "executable" and capability_name in skill.data["allowed_capabilities"]
        ]

    def fingerprint(self) -> dict[str, str]:
        return {skill_id: skill.content_hash for skill_id, skill in sorted(self.skills.items())}


# ----------------------------------------------------------------------
# Markdown helpers
# ----------------------------------------------------------------------
def _split_front_matter(text: str) -> tuple[str, str]:
    if not text.startswith("---"):
        raise error("skill_invalid", "missing YAML front-matter")
    parts = text.split("---", 2)
    if len(parts) < 3:
        raise error("skill_invalid", "unterminated YAML front-matter")
    return parts[1], parts[2]


def _section(body: str, title: str) -> str:
    match = re.search(rf"^##\s+{re.escape(title)}\s*$", body, re.MULTILINE)
    if not match:
        return ""
    rest = body[match.end() :]
    end = re.search(r"^##\s+", rest, re.MULTILINE)
    return rest[: end.start()] if end else rest


def _table_rows(section: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in section.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        rows.append(cells)
    if len(rows) < 2:
        return []
    header = rows[0]
    body = [row for row in rows[2:] if not all(set(cell) <= {"-", ":", " "} for cell in row)]
    return [header] + body


def _flow_rows(body: str) -> list[list[str]]:
    rows = _table_rows(_section(body, "Flow"))
    return rows[1:] if len(rows) > 1 else []


def _parse_flow(body: str, skill_id: str) -> list[dict[str, Any]]:
    rows = _table_rows(_section(body, "Flow"))
    if not rows:
        return []
    header = [cell.lower() for cell in rows[0]]
    if header != _FLOW_COLUMNS:
        raise error("skill_invalid", f"{skill_id}: Flow columns must be {_FLOW_COLUMNS}, got {header}")
    steps = []
    for row in rows[1:]:
        if len(row) != len(_FLOW_COLUMNS):
            raise error("skill_invalid", f"{skill_id}: Flow row has {len(row)} cells")
        cells = dict(zip(header, row))
        steps.append(
            {
                "step_id": _strip_ticks(cells["step_id"]),
                "capability": _strip_ticks(cells["capability"]),
                "args": _parse_args(_strip_ticks(cells["args"])),
                "depends_on": _parse_list(_strip_ticks(cells["depends_on"])),
                "on_failure": _strip_ticks(cells["on_failure"]),
            }
        )
    return steps


def _strip_ticks(value: str) -> str:
    value = value.strip()
    if value.startswith("`") and value.endswith("`"):
        return value[1:-1].strip()
    return value


def _parse_list(value: str) -> list[str]:
    if value in {"", "—", "-", "–", "none"}:
        return []
    return [item.strip() for item in value.replace("`", "").split(",") if item.strip()]


def _parse_args(value: str) -> dict[str, Any]:
    if not value:
        return {}
    result: dict[str, Any] = {}
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise error("skill_invalid", f"invalid Flow args: {part!r}")
        key, raw = part.split("=", 1)
        key = key.strip()
        raw = raw.strip()
        if raw.startswith("{") and raw.endswith("}"):
            result[key] = raw
        elif raw.startswith('"') and raw.endswith('"'):
            result[key] = raw[1:-1]
        elif raw in {"true", "false"}:
            result[key] = raw == "true"
        else:
            try:
                result[key] = int(raw)
            except ValueError:
                result[key] = raw
    return result


def _iter_arg_values(args: Mapping[str, Any]) -> Iterable[Any]:
    for value in args.values():
        if isinstance(value, Mapping):
            yield from _iter_arg_values(value)
        elif isinstance(value, list):
            yield from value
        else:
            yield value
