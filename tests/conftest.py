"""Shared test rig: tmp project copy + compiled fixture registry + fake root."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Callable, Mapping

import pytest

from runtime.clock import FixedClock
from runtime.config import load_config
from runtime.harness import Harness
from runtime.registry import Registry
from runtime.snapshot import latest_message_from_turn
from runtime.store import Database
from runtime.tasks import TaskStore
from tools.compile_skills import compile_project

FIXTURE_PROJECT = Path(__file__).resolve().parent / "fixtures" / "project"

DEFAULT_CRITERIA = [
    {
        "criterion_id": "c1",
        "text": "Trạng thái cuối đúng như yêu cầu.",
        "required": True,
        "kind": "action_state",
        "verification": "readback",
        "verifier": {"kind": "observation_provenance"},
    }
]


class QueueRoot:
    """Deterministic predictor: decisions are queued by the test."""

    def __init__(self) -> None:
        self.queue: list[Any] = []
        self.prompts: list[dict[str, Any]] = []

    def push(self, item: Any) -> None:
        self.queue.append(item)

    def predict(self, prompt: str) -> Any:
        snapshot = json.loads(prompt)
        self.prompts.append(snapshot)
        if not self.queue:
            raise AssertionError("QueueRoot has no queued decision")
        item = self.queue.pop(0)
        if callable(item):
            item = item(snapshot)
        if isinstance(item, str):
            return item
        if not isinstance(item, dict):
            raise item if isinstance(item, Exception) else ValueError(item)
        decision = dict(item)
        decision.setdefault("schema_version", "root-decision/2.0")
        decision.setdefault("request_id", snapshot["request_id"])
        decision.setdefault("task_id", snapshot["task_id"])
        decision.setdefault("task_revision", snapshot["task_revision"])
        decision.setdefault("evidence_refs", [])
        return decision


class Rig:
    def __init__(self, project: Path, config: dict[str, Any], store: TaskStore, registry: Registry, clock: FixedClock, root: QueueRoot, harness: Harness) -> None:
        self.project = project
        self.config = config
        self.store = store
        self.registry = registry
        self.clock = clock
        self.root = root
        self.harness = harness

    # ------------------------------------------------------------------
    def create_task(self, *, label: str = "Tác vụ thử", criteria: list[dict[str, Any]] | None = None, goal: str | None = None) -> dict[str, Any]:
        return self.harness.create_task(
            label=label,
            goal=goal or "Thực hiện yêu cầu kiểm thử.",
            criteria=criteria or DEFAULT_CRITERIA,
        )

    def last_event(self, task_id: str) -> dict[str, Any]:
        return self.store.log.last_for_task(task_id, 1)[-1]

    def turn(self, text: str, *, explicit_target: Mapping[str, Any] | None = None):
        return self.harness.router.create_turn(text, explicit_target=dict(explicit_target) if explicit_target else None)

    def start(
        self,
        text: str = "Thực hiện yêu cầu",
        *,
        criteria: list[dict[str, Any]] | None = None,
        label: str = "Tác vụ thử",
        goal: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        task = self.create_task(label=label, criteria=criteria, goal=goal)
        turn = self.turn(text)
        advance = self.harness.advance(
            task["task_id"],
            {"type": "user_request", "event_id": self.last_event(task["task_id"])["event_id"], "turn_id": turn["turn_id"], "payload": {}},
            latest_message=latest_message_from_turn(turn),
        )
        return task, turn, advance

    def advance(self, task: Mapping[str, Any], *, trigger_type: str = "tool_result", latest_message: Mapping[str, Any] | None = None) -> dict[str, Any]:
        event = self.last_event(task["task_id"])
        return self.harness.advance(
            task["task_id"],
            {"type": trigger_type, "event_id": event["event_id"], "turn_id": None, "payload": {}},
            latest_message=latest_message,
        )

    def add_skill(self, directory: str, text: str) -> Path:
        skill_dir = self.project / "skills" / directory
        skill_dir.mkdir(parents=True, exist_ok=True)
        path = skill_dir / "SKILL.md"
        path.write_text(text, encoding="utf-8")
        return path

    def recompile(self) -> Registry:
        skills, registry = compile_project(self.project)
        self.registry = registry
        self.harness.registry = registry
        self.harness.snapshot_builder.registry = registry
        return registry

    def events(self, task_id: str) -> list[dict[str, Any]]:
        return self.store.log.for_task(task_id)


def build_rig(project: Path, *, config_overrides: Mapping[str, Any] | None = None, root: QueueRoot | None = None, token_counter=None) -> Rig:
    config = load_config(None, project)
    config["resources"]["mode"] = "fake"
    config["model"]["model_version"] = "test-root/1.0.0"
    if config_overrides:
        for key, value in config_overrides.items():
            if isinstance(value, Mapping) and isinstance(config.get(key), Mapping):
                config[key].update(value)
            else:
                config[key] = value
    compile_project(project)
    registry = Registry.build(project, compiled_dir=project / "data" / "compiled" / "skills")
    store = TaskStore(Database(project / "data" / "journal.db"), FixedClock())
    predictor = root or QueueRoot()
    harness = Harness(
        store=store,
        registry=registry,
        clock=store.clock,
        config=config,
        predictor=predictor,
        project_root=str(project),
        token_counter=token_counter,
    )
    return Rig(project, config, store, registry, store.clock, predictor, harness)


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    project = tmp_path / "project"
    shutil.copytree(FIXTURE_PROJECT, project)
    return build_rig(project)


@pytest.fixture
def project_copy(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    shutil.copytree(FIXTURE_PROJECT, project)
    return project


SKILL_TEMPLATE = """---
skill_id: {skill_id}
version: 1.0.0
kind: {kind}
status: {status}
allowed_resources:{resources}
resource_scope: {scope}
trigger:
  description: Mô tả kiểm thử.
  examples: ["ví dụ một", "ví dụ hai", "ví dụ ba"]
variables:{variables}
completion_checks:{checks}
failure_modes:
  - {{ when: error, then: abort }}
provenance: {{ author: tests, created_at: "2026-12-10", source: test }}
{decision_type}---

# Test skill

## Flow
{flow}
"""


def skill_text(
    skill_id: str,
    *,
    kind: str = "executable",
    status: str = "validated",
    resources: list[tuple[str, str]] | None = None,
    scope: list[str] | None = None,
    variables: list[tuple[str, str, bool]] | None = None,
    checks: list[str] | None = None,
    flow: str | None = None,
    decision_type: str | None = None,
) -> str:
    resources = resources if resources is not None else [("test.echo", "resources/test.echo/")]
    scope = scope if scope is not None else ["test.echo"]
    variables = variables or []
    checks = checks or []
    lines_resources = " []" if not resources else "\n" + "\n".join(f"  - {{ id: {rid}, path: {path} }}" for rid, path in resources)
    lines_variables = " []" if not variables else "\n" + "\n".join(
        f"  - {{ name: {name}, type: {typ}, required: {'true' if required else 'false'}, resolution: from_user }}"
        for name, typ, required in variables
    )
    lines_checks = " []" if not checks else "\n" + "\n".join(
        f"  - {{ check_id: c{index + 1}, kind: output_assert, expr: \"{expr}\" }}" for index, expr in enumerate(checks)
    )
    if flow is None:
        flow = "| # | step_id | capability | args | depends_on | on_failure |\n|---|---|---|---|---|---|\n| 1 | s1 | `test.echo` | `text={text}` | — | `abort` |"
    if not variables and flow:
        import re

        names = list(dict.fromkeys(re.findall(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", flow)))
        if names:
            variables = [(name, "string", True) for name in names]
            lines_variables = "\n" + "\n".join(
                f"  - {{ name: {name}, type: string, required: true, resolution: from_user }}" for name in names
            )
    if kind == "advisory":
        flow = ""
        lines_resources = " []"
        scope = []
        lines_checks = " []"
        lines_variables = " []"
    return SKILL_TEMPLATE.format(
        skill_id=skill_id,
        kind=kind,
        status=status,
        resources=lines_resources,
        scope=json.dumps(scope, ensure_ascii=False),
        variables=lines_variables,
        checks=lines_checks,
        decision_type=f"decision_type: {decision_type}\n" if decision_type else "",
        flow="\n" + flow if flow else "",
    )
