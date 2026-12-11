import pytest

from runtime.errors import HarnessError
from runtime.skills import SkillCompiler, SkillRegistry
from tests.conftest import skill_text

ECHO_FLOW = "| # | step_id | capability | args | depends_on | on_failure |\n|---|---|---|---|---|---|\n| 1 | s1 | `test.echo` | `text={text}` | — | `abort` |"


def compile_text(rig, text: str, directory: str):
    path = rig.add_skill(directory, text)
    return SkillCompiler(rig.registry.resources).compile_file(path)


def expect_invalid(rig, text: str, directory: str, needle: str = ""):
    with pytest.raises(HarnessError) as caught:
        compile_text(rig, text, directory)
    assert caught.value.code == "skill_invalid"
    if needle:
        assert needle.lower() in caught.value.message.lower()
    return caught.value


def test_st01_missing_front_matter_field(rig):
    text = skill_text("system.test.echo").replace("failure_modes:\n  - { when: error, then: abort }\n", "")
    expect_invalid(rig, text, "system.test.echo", "failure_modes")


def test_st02_bad_namespace(rig):
    expect_invalid(rig, skill_text("system.echo"), "system.echo", "3 levels")
    expect_invalid(rig, skill_text("tool.echo"), "tool.echo", "namespace")


def test_st03_capability_outside_allowlist(rig):
    flow = "| # | step_id | capability | args | depends_on | on_failure |\n|---|---|---|---|---|---|\n| 1 | s1 | `test.write` | `path={path}, content={content}` | — | `abort` |"
    text = skill_text(
        "system.test.echo",
        resources=[("test.echo", "resources/test.echo/")],
        variables=[("path", "string", True), ("content", "string", True)],
        flow=flow,
    )
    expect_invalid(rig, text, "system.test.echo", "outside allowlist")


def test_st04_missing_resource(rig):
    text = skill_text("system.test.echo", resources=[("test.missing", "resources/test.missing/")], scope=[])
    expect_invalid(rig, text, "system.test.echo", "does not exist")


def test_st05_undeclared_variable(rig):
    flow = "| # | step_id | capability | args | depends_on | on_failure |\n|---|---|---|---|---|---|\n| 1 | s1 | `test.echo` | `text={missing}` | — | `abort` |"
    text = skill_text("system.test.echo", variables=[("text", "string", True)], flow=flow)
    expect_invalid(rig, text, "system.test.echo", "undeclared variable")


def test_st06_completion_check_uses_write_capability(rig):
    text = skill_text("system.test.echo", checks=["test.write"], flow=ECHO_FLOW)
    expect_invalid(rig, text, "system.test.echo", "read capabilities")


def test_st07_compilation_is_deterministic(rig):
    compiler = SkillCompiler(rig.registry.resources)
    path = rig.project / "skills" / "system.test.echo" / "SKILL.md"
    hashes = {compiler.compile_file(path).content_hash for _ in range(10)}
    assert len(hashes) == 1


def test_st09_research_must_be_read_only(rig):
    flow = "| # | step_id | capability | args | depends_on | on_failure |\n|---|---|---|---|---|---|\n| 1 | s1 | `test.write` | `path={path}, content={content}` | — | `abort` |"
    text = skill_text(
        "research.test.write",
        resources=[("test.write", "resources/test.write/")],
        scope=["test.file/{path}"],
        variables=[("path", "string", True), ("content", "string", True)],
        flow=flow,
    )
    expect_invalid(rig, text, "research.test.write", "read-only")


def test_st10_advisory_cannot_have_flow(rig):
    text = """---
skill_id: research.test.ask
version: 1.0.0
kind: advisory
status: validated
allowed_resources: []
resource_scope: []
trigger:
  description: Hỏi lại người dùng.
  examples: ["a", "b", "c"]
variables: []
completion_checks: []
failure_modes: []
decision_type: ask_user
provenance: { author: tests, created_at: "2026-12-10", source: test }
---

## Flow
| # | step_id | capability | args | depends_on | on_failure |
|---|---|---|---|---|---|
| 1 | s1 | `test.echo` | `text={text}` | — | `abort` |
"""
    expect_invalid(rig, text, "research.test.ask", "advisory skill cannot have")


def test_st11_draft_skill_not_projected(rig):
    text = skill_text("system.test.echo", status="draft", flow=ECHO_FLOW)
    compiled = compile_text(rig, text, "system.test.echo")
    registry = SkillRegistry([compiled.data])
    assert registry.project("echo") == []


def test_st12_skill_created_draft_does_not_block_bootstrap(rig):
    text = skill_text("skill_created", status="draft", flow=ECHO_FLOW)
    compile_text(rig, text, "skill_created")
    rig.registry.skills.bootstrap_ok()  # system.state.report is validated


def test_st13_deprecated_not_projected(rig):
    text = skill_text("system.test.echo", status="deprecated", flow=ECHO_FLOW)
    compiled = compile_text(rig, text, "system.test.echo")
    registry = SkillRegistry([compiled.data])
    assert registry.project("echo") == []


def test_st14_absolute_path_rejected(rig):
    text = skill_text("system.test.echo", resources=[("test.echo", "C:\\fixtures\\test.echo\\")])
    expect_invalid(rig, text, "system.test.echo", "absolute")


def test_st15_path_mismatch_rejected(rig):
    text = skill_text("system.test.echo", resources=[("test.echo", "resources/other/")])
    expect_invalid(rig, text, "system.test.echo", "must be resources/test.echo/")


def test_st16_mixed_read_write_skill_rejected(rig):
    text = skill_text(
        "system.test.mixed",
        resources=[("test.echo", "resources/test.echo/"), ("test.write", "resources/test.write/")],
        scope=["test.echo", "test.file/{path}"],
        variables=[("text", "string", True)],
        flow=ECHO_FLOW,
    )
    expect_invalid(rig, text, "system.test.mixed", "not both")
