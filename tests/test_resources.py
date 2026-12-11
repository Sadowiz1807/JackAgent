from pathlib import Path

import pytest

from runtime.errors import HarnessError
from runtime.registry import Registry
from runtime.resources import ResourceContext, ResourceRegistry
from runtime.skills import SkillRegistry
from tools.approve_skills import promote
from tools.compile_skills import compile_project

PROJECT = Path(__file__).resolve().parents[1]


def test_real_resources_load_and_public_view_is_clean():
    registry = ResourceRegistry(PROJECT, PROJECT / "data").load()
    assert {"system.read_state", "audio.list_outputs", "audio.set_volume"} <= set(registry.capabilities)
    public = registry.public_view()
    for capability in public:
        assert "executor_binding" not in capability
        assert "permission_scope" not in capability["execution"]


def test_real_executors_fake_mode_readback():
    registry = ResourceRegistry(PROJECT, PROJECT / "data").load()
    context = ResourceContext(PROJECT, PROJECT / "data", {"mode": "fake"})
    state = registry.executor("system.read_state")({}, context)
    assert state["status"] == "succeeded" and state["data"]["memory_total_mb"] > 0
    volume = registry.executor("audio.set_volume")({"device_id": "speaker_main", "level_pct": 30}, context)
    assert volume["status"] == "succeeded"
    assert volume["verification"] == {"status": "verified", "method": "readback"}
    devices = registry.executor("audio.list_outputs")({}, context)
    assert devices["data"]["default_id"] == "speaker_main"


def test_project_skills_compile_draft_and_bootstrap_gate():
    skills, _registry = compile_project(PROJECT)
    assert skills.get("system.state.report").status == "draft"
    with pytest.raises(HarnessError) as caught:
        skills.bootstrap_ok()
    assert caught.value.code == "skill_invalid"


def test_promote_requires_explicit_review_and_bumps_patch(tmp_path):
    skill_dir = tmp_path / "skills" / "system.state.report"
    skill_dir.mkdir(parents=True)
    skill_file = skill_dir / "SKILL.md"
    original = (PROJECT / "skills" / "system.state.report" / "SKILL.md").read_text(encoding="utf-8")
    skill_file.write_text(original, encoding="utf-8")
    assert promote(skill_file) is True
    promoted = skill_file.read_text(encoding="utf-8")
    assert "status: validated" in promoted
    assert "version: 0.1.1" in promoted
    assert promote(skill_file) is False
