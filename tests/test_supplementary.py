"""Supplementary contract checks T30–T39 (subset implemented in this build)."""

import copy
import json

import pytest

from contracts.schema import schema_errors
from runtime.errors import HarnessError
from runtime.skills import SkillRegistry
from runtime.validate import validate_output
from tests.conftest import skill_text
from tests.test_harness import _finish_after, _start_confirmation


# T32 — confirmation expiry and registry mismatch
def test_t32_confirmation_expiry(rig):
    _task, question = _start_confirmation(rig)
    rig.clock.advance(700)
    with pytest.raises(HarnessError) as caught:
        rig.harness.permissions.verify(
            question_id=question["question_id"],
            question_version=1,
            registry_version=rig.registry.version,
            task_revision=rig.store.require_task(question["task_id"])["revision"],
        )
    assert caught.value.code == "permission_denied"


def test_t32_confirmation_registry_mismatch(rig):
    _task, question = _start_confirmation(rig)
    rig.registry.version = "f" * 64
    with pytest.raises(HarnessError) as caught:
        rig.harness.permissions.verify(
            question_id=question["question_id"],
            question_version=1,
            registry_version=rig.registry.version,
            task_revision=rig.store.require_task(question["task_id"])["revision"],
        )
    assert caught.value.code == "registry_version_mismatch"


# T33 — segmentation keeps spans and per-segment routing
def test_t33_turn_segmentation(rig):
    turn = rig.harness.router.create_turn("mở A và đặt B")
    record = rig.harness.router.build_segments(turn, requested=[{"quote": "mở A"}, {"quote": "đặt B"}])
    segments = record["segments"]
    assert [segment["segment_id"] for segment in segments] == ["turn_0001:seg_01", "turn_0001:seg_02"]
    assert segments[0]["source"]["span"] == {"start": 0, "end": 4}
    assert segments[1]["source"]["span"] == {"start": 8, "end": 13}
    decisions = [
        rig.harness.router.decide(turn, segment, {"route_type": "new_task", "target_task_id": None, "explicit_target": None}, tasks=[])
        for segment in segments
    ]
    assert [decision["segment_id"] for decision in decisions] == [segment["segment_id"] for segment in segments]
    assert all(decision["route_type"] == "new_task" for decision in decisions)


# T34 — request metadata pinned outside the prompt and immutable
def test_t34_request_metadata_pinned(rig):
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    rig.start()
    row = rig.store.db.conn.execute("SELECT * FROM requests").fetchone()
    assert row["model_version"] == rig.config["model"]["model_version"]
    assert row["registry_version"] == rig.registry.version
    assert row["snapshot_id"].startswith("snap_")
    with pytest.raises(Exception):
        rig.store.db.conn.execute("UPDATE requests SET model_version = 'other' WHERE request_id = ?", (row["request_id"],))


# T35 — advisory skills project with no steps/allowlist and never dispatch
def test_t35_advisory_projection(rig):
    path = rig.add_skill(
        "research.test.ask",
        skill_text("research.test.ask", kind="advisory", decision_type="ask_user", flow=""),
    )
    from runtime.skills import SkillCompiler

    compiled = SkillCompiler(rig.registry.resources).compile_file(path)
    registry = SkillRegistry([compiled.data])
    projection = registry.project("hỏi")[0]
    assert projection["kind"] == "advisory"
    assert projection["steps"] == []
    assert projection["allowed_capabilities"] == []


# T36 — missing_fields must resolve inside the declared argument_context
def test_t36_missing_fields_context(rig):
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    rig.start()
    snapshot = copy.deepcopy(rig.root.prompts[0])
    decision = {
        "schema_version": "root-decision/2.0",
        "request_id": snapshot["request_id"],
        "task_id": snapshot["task_id"],
        "task_revision": snapshot["task_revision"],
        "decision": {
            "type": "ask_user",
            "question": {
                "text": f"{snapshot['task']['label']}: mức nào?",
                "purpose": "missing_argument",
                "argument_context": {"name": "test.echo", "version": "1.0.0"},
                "missing_fields": ["/level_pct"],
                "choices": [],
                "allow_free_text": True,
            },
        },
        "evidence_refs": [],
    }
    with pytest.raises(HarnessError) as caught:
        validate_output(decision, snapshot)
    assert caught.value.code == "schema_invalid"


# T37 — memory-backed fact revoked before dispatch blocks the call
def test_t37_revoked_memory_fact_blocks_dispatch(rig):
    def decision(snapshot):
        message = snapshot["latest_message"]["id"]
        return {
            "decision": {
                "type": "call_tools",
                "skill_id": "system.test.write",
                "calls": [
                    {
                        "proposal_id": "p1",
                        "name": "test.write",
                        "version": "1.0.0",
                        "depends_on": [],
                        "arguments": {"path": "a.txt", "content": "xin chào"},
                        "argument_sources": {
                            "/path": {"kind": "fact", "ref": "preferred_path", "pointer": ""},
                            "/content": {"kind": "msg_span", "ref": message, "quote": "xin chào"},
                        },
                    }
                ],
            }
        }

    task = rig.create_task()
    source = rig.last_event(task["task_id"])["event_id"]
    memory = rig.harness.memory.propose(
        kind="preference",
        scope={"user_id": "local_user"},
        key="preferred_path",
        value="a.txt",
        source_event_ids=[source],
    )
    rig.root.push(decision)
    turn = rig.turn("xin chào")
    rig.harness.advance(
        task["task_id"],
        {"type": "user_request", "event_id": source, "turn_id": turn["turn_id"], "payload": {}},
        latest_message={"id": "msg_0001", "turn_id": turn["turn_id"], "text_raw": "xin chào", "text_normalized": "xin chào", "explicit_target": None, "reply_to": None, "asr": None},
    )
    rig.harness.memory.revert(memory["memory_id"], memory["version"])
    intent = rig.store.outbox_rows(["QUEUED"])[0]
    rig.harness.scheduler.dispatch_one(intent)
    assert rig.store.get_outbox(intent["call_id"])["status"] == "SKIPPED"


# T38 — informational evidence needs content + citation, not just a fetch
def test_t38_informational_evidence(rig):
    criteria = [
        {
            "criterion_id": "c1",
            "text": "Trả lời có nguồn và trích dẫn.",
            "required": True,
            "kind": "informational",
            "verification": "output_assert",
            "verifier": {
                "kind": "citation",
                "source_ref": "https://example.test/fixture",
                "quote_contains": "vàng",
            },
        }
    ]

    def search_decision(snapshot):
        message = snapshot["latest_message"]["id"]
        return {
            "decision": {
                "type": "call_tools",
                "skill_id": "research.web.search",
                "calls": [
                    {
                        "proposal_id": "p1",
                        "name": "test.web_search",
                        "version": "1.0.0",
                        "depends_on": [],
                        "arguments": {"query": "vàng"},
                        "argument_sources": {"/query": {"kind": "msg_span", "ref": message, "quote": "vàng"}},
                    }
                ],
            }
        }

    rig.root.push(search_decision)
    task, _turn, _result = rig.start(text="tìm giá vàng", criteria=criteria)
    rig.harness.scheduler.dispatch_pending(parallel=False)
    rig.root.push(_finish_after(rig, "test.web_search"))
    result = rig.advance(task, trigger_type="tool_result")
    assert rig.store.require_task(task["task_id"])["status"] == "COMPLETED"


# T39 — latest_message is a closed object
def test_t39_latest_message_closed(rig):
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    rig.start()
    snapshot = copy.deepcopy(rig.root.prompts[0])
    snapshot["latest_message"]["extra"] = "nope"
    errors = schema_errors(snapshot, "root-step-2.0")
    assert any("extra" in error for error in errors)
