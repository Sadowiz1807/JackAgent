"""Regression tests for H02–H07 hardening (context, authorization, scheduler,
segments, recovery)."""

from __future__ import annotations

import json
import sys
import time

import pytest

from contracts.serialize import serialize_prompt
from runtime.errors import HarnessError
from runtime.snapshot import latest_message_from_turn
from tests.conftest import build_rig
from tests.test_harness import _start_confirmation, _finish_after


# ----------------------------------------------------------------------
# H03 — model profile, output reservation, protected evidence
# ----------------------------------------------------------------------
def test_h03_model_profile_limit_and_output_reserve(project_copy):
    rig = build_rig(
        project_copy,
        config_overrides={"model": {"context_limit_tokens": 900, "max_new_tokens": 200}},
        token_counter=lambda text: len(text) // 20,
    )
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    rig.start(goal="mục tiêu " + "dài " * 50)
    snapshot = rig.root.prompts[0]
    prompt_tokens = len(serialize_prompt(snapshot)) // 20
    assert prompt_tokens + 200 <= 900
    assert 0 < snapshot["budget"]["context_tokens_remaining"] < 700


def test_h03_reads_model_profile_not_top_level(project_copy):
    rig = build_rig(
        project_copy,
        config_overrides={"model": {"context_limit_tokens": 1200, "max_new_tokens": 100}, "context_limit_tokens": 300},
        token_counter=lambda text: len(text) // 20,
    )
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    rig.start()
    assert rig.root.prompts[0]["budget"]["context_tokens_remaining"] > 300


def test_h03_protected_observation_survives_trim(rig):
    task = rig.create_task(goal="mục tiêu")
    trigger = {"type": "recovery", "event_id": rig.last_event(task["task_id"])["event_id"], "turn_id": None, "payload": {}}
    protected = "obs_protected"
    rig.store.commit(
        task["task_id"],
        "observation_recorded",
        {
            "id": protected,
            "source": "test.state",
            "source_event_ids": [trigger["event_id"]],
            "observed_at": rig.clock.now_iso(),
            "revision": rig.store.require_task(task["task_id"])["revision"],
            "trust": "local_state",
            "resource": {"key": "test.state", "revision": 0},
            "data": {"value": 1},
        },
    )
    for index in range(6):
        rig.store.commit(
            task["task_id"],
            "observation_recorded",
            {
                "id": f"obs_noise_{index}",
                "source": "test.echo",
                "source_event_ids": [trigger["event_id"]],
                "observed_at": rig.clock.now_iso(),
                "revision": rig.store.require_task(task["task_id"])["revision"],
                "trust": "derived",
                "data": {"blob": "x" * 4000},
            },
        )
    rig.store.update_task(task["task_id"], facts=[{"key": "state", "value": 1, "source_ref": protected, "source_revision": 0, "as_of": "2026-12-10T12:00:00.000Z"}])
    rig.config["model"]["context_limit_tokens"] = 1600
    rig.config["model"]["max_new_tokens"] = 100
    rig.harness.snapshot_builder.token_counter = lambda text: len(text) // 10
    snapshot = rig.harness.snapshot_builder.build(
        task["task_id"], trigger, request_id=rig.store.next_request_id()
    )
    assert protected in [observation["id"] for observation in snapshot["observations"]]
    assert all(observation["id"] != "obs_noise_0" for observation in snapshot["observations"])


def test_h03_overflow_when_only_protected_remains(rig):
    task = rig.create_task(goal="mục tiêu")
    trigger = {"type": "recovery", "event_id": rig.last_event(task["task_id"])["event_id"], "turn_id": None, "payload": {}}
    rig.store.commit(
        task["task_id"],
        "observation_recorded",
        {
            "id": "obs_big",
            "source": "test.echo",
            "source_event_ids": [trigger["event_id"]],
            "observed_at": rig.clock.now_iso(),
            "revision": rig.store.require_task(task["task_id"])["revision"],
            "trust": "derived",
            "data": {"blob": "x" * 5000},
        },
    )
    rig.store.update_task(task["task_id"], facts=[{"key": "state", "value": 1, "source_ref": "obs_big", "source_revision": 0, "as_of": "2026-12-10T12:00:00.000Z"}])
    rig.config["model"]["context_limit_tokens"] = 500
    rig.config["model"]["max_new_tokens"] = 100
    rig.harness.snapshot_builder.token_counter = lambda text: len(text) // 10
    with pytest.raises(HarnessError) as caught:
        rig.harness.snapshot_builder.build(task["task_id"], trigger, request_id=rig.store.next_request_id())
    assert caught.value.code == "context_overflow"


# ----------------------------------------------------------------------
# H04 — authorization at commit and dispatch
# ----------------------------------------------------------------------
def _web_call(snapshot):
    message = snapshot["latest_message"]["id"]
    return {
        "decision": {
            "type": "call_tools",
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


def test_h04_external_search_policy_disabled(project_copy):
    rig = build_rig(project_copy, config_overrides={"policy": {"external_search_enabled": False}})
    rig.root.push(_web_call)
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    task, _turn, result = rig.start(text="tìm giá vàng")
    assert result["status"] == "failed"
    rejected = [event for event in rig.events(task["task_id"]) if event["type"] == "decision_rejected"]
    assert rejected[0]["payload"]["reason_code"] == "permission_denied"


def test_h04_registry_change_between_queue_and_dispatch(rig):
    rig.root.push(
        {
            "decision": {
                "type": "call_tools",
                "calls": [
                    {
                        "proposal_id": "p1",
                        "name": "test.echo",
                        "version": "1.0.0",
                        "depends_on": [],
                        "arguments": {"text": "xin chào"},
                        "argument_sources": {"/text": {"kind": "msg_span", "ref": "msg_0001", "quote": "xin chào"}},
                    }
                ],
            }
        }
    )
    task, _turn, _result = rig.start(text="xin chào")
    intent = rig.store.outbox_rows(["QUEUED"])[0]
    rig.registry.version = "f" * 64
    assert rig.harness.scheduler.dispatch_one(intent)["error"] == "registry_version_mismatch"
    assert rig.store.get_outbox(intent["call_id"])["status"] == "SKIPPED"


def test_h04_permission_scope_revoked(project_copy):
    rig = build_rig(project_copy, config_overrides={"security": {"granted_permission_scopes": []}})
    rig.root.push(
        {
            "decision": {
                "type": "call_tools",
                "calls": [
                    {
                        "proposal_id": "p1",
                        "name": "test.echo",
                        "version": "1.0.0",
                        "depends_on": [],
                        "arguments": {"text": "xin chào"},
                        "argument_sources": {"/text": {"kind": "msg_span", "ref": "msg_0001", "quote": "xin chào"}},
                    }
                ],
            }
        }
    )
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    task, _turn, _result = rig.start(text="xin chào")
    rejected = [event for event in rig.events(task["task_id"]) if event["type"] == "decision_rejected"]
    assert rejected[0]["payload"]["reason_code"] == "permission_denied"


def test_h04_advisory_enforcement_not_allowed_on_real(project_copy):
    rig = build_rig(project_copy, config_overrides={"policy": {"skill_enforcement": "advisory"}, "resources": {"mode": "real"}})
    rig.root.push(
        {
            "decision": {
                "type": "call_tools",
                "skill_id": "system.test.echo",
                "calls": [
                    {
                        "proposal_id": "p1",
                        "name": "test.echo",
                        "version": "1.0.0",
                        "depends_on": [],
                        "arguments": {"text": "xin chào"},
                        "argument_sources": {"/text": {"kind": "msg_span", "ref": "msg_0001", "quote": "xin chào"}},
                    }
                ],
            }
        }
    )
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    task, _turn, _result = rig.start(text="xin chào")
    rejected = [event for event in rig.events(task["task_id"]) if event["type"] == "decision_rejected"]
    assert rejected[0]["payload"]["reason_code"] == "permission_denied"


def test_h02_web_citation_does_not_auto_complete(rig):
    criteria = [
        {
            "criterion_id": "c1",
            "text": "Trả lời có nguồn.",
            "required": True,
            "kind": "informational",
            "verification": "output_assert",
            "verifier": {"kind": "citation"},
        }
    ]
    rig.root.push(_web_call)
    task, _turn, _result = rig.start(text="tìm giá vàng", criteria=criteria)
    rig.harness.scheduler.dispatch_pending(parallel=False)
    observation = [item for item in rig.store.observations_for_task(task["task_id"]) if item["source"] == "test.web_search"][0]
    rig.store.update_task(
        task["task_id"],
        criteria_results=[{"criterion_id": "c1", "status": "met", "evidence_refs": [observation["id"]]}],
    )
    assert rig.harness.maybe_auto_complete(task["task_id"]) is None


# ----------------------------------------------------------------------
# H05 — atomic claim and timeout fencing
# ----------------------------------------------------------------------
def test_h05_atomic_claim_conflict(rig):
    rig.root.push(
        {
            "decision": {
                "type": "call_tools",
                "calls": [
                    {
                        "proposal_id": "p1",
                        "name": "test.echo",
                        "version": "1.0.0",
                        "depends_on": [],
                        "arguments": {"text": "xin chào"},
                        "argument_sources": {"/text": {"kind": "msg_span", "ref": "msg_0001", "quote": "xin chào"}},
                    }
                ],
            }
        }
    )
    _task, _turn, _result = rig.start(text="xin chào")
    intent = rig.store.outbox_rows(["QUEUED"])[0]
    assert rig.harness.scheduler._mark_dispatching(intent) is True
    assert rig.harness.scheduler._mark_dispatching(intent) is False
    assert rig.store.get_outbox(intent["call_id"])["status"] == "DISPATCHING"


def test_h05_timeout_blocks_resource(rig):
    rig.registry.resources.capabilities["test.slow_a"]["execution"]["timeout_ms"] = 50
    calls = []
    for index in range(2):
        calls.append(
            {
                "proposal_id": f"p{index + 1}",
                "name": "test.slow_a" if index == 0 else "test.slow_a",
                "version": "1.0.0",
                "depends_on": [],
                "arguments": {},
                "argument_sources": {},
            }
        )
    rig.root.push({"decision": {"type": "call_tools", "calls": calls}})
    _task, _turn, _result = rig.start()
    results = rig.harness.scheduler.dispatch_pending(parallel=False)
    first = rig.store.get_outbox(results[0][0]["call_id"])
    second = rig.store.get_outbox(results[1][0]["call_id"])
    assert first["status"] == "UNKNOWN"
    assert second["status"] == "SKIPPED"
    assert rig.store.db.conn.execute("SELECT COUNT(*) AS n FROM resource_blocks").fetchone()["n"] == 1


def test_h05_parallel_dispatch_respects_cap(rig):
    scheduler = rig.harness.scheduler
    scheduler.config["scheduler"]["max_parallel_calls"] = 2
    active = 0
    maximum = 0
    lock = __import__("threading").Lock()

    def fake_dispatch(row):
        nonlocal active, maximum
        with lock:
            active += 1
            maximum = max(maximum, active)
        time.sleep(0.03)
        with lock:
            active -= 1
        return {"status": "succeeded"}

    scheduler.pending = lambda: [{"call_id": f"call_{index}", "task_id": "task_1"} for index in range(6)]
    scheduler.dispatch_one = fake_dispatch
    scheduler.dispatch_pending(parallel=True)
    assert maximum <= 2


# ----------------------------------------------------------------------
# H06 — segment-scoped task context
# ----------------------------------------------------------------------
def test_h06_segments_scope_task_goal_and_message(rig):
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    results = rig.harness.submit_turn(
        "mở A và đặt B",
        segments=[{"quote": "mở A"}, {"quote": "đặt B"}],
        route_decisions=[
            {"route_type": "new_task", "target_task_id": None, "explicit_target": None},
            {"route_type": "new_task", "target_task_id": None, "explicit_target": None},
        ],
        auto_run=False,
    )
    assert [result["status"] for result in results] == ["task_created", "task_created"]
    tasks = sorted(rig.store.list_tasks(), key=lambda item: item["task_id"])
    assert "mở A" in tasks[0]["goal"] and "đặt B" not in tasks[0]["goal"]
    assert "đặt B" in tasks[1]["goal"] and "mở A" not in tasks[1]["goal"]
    prompts = rig.root.prompts
    assert prompts[0]["latest_message"]["text_raw"] == "mở A"
    assert prompts[1]["latest_message"]["text_raw"] == "đặt B"
    assert prompts[0]["trigger"]["payload"]["segment_id"].endswith("seg_01")
    assert prompts[1]["trigger"]["payload"]["segment_id"].endswith("seg_02")


# ----------------------------------------------------------------------
# H07 — recovery restores evidence, running state, stop ack, confirmations
# ----------------------------------------------------------------------
def _queue_echo(rig):
    rig.root.push(
        {
            "decision": {
                "type": "call_tools",
                "calls": [
                    {
                        "proposal_id": "p1",
                        "name": "test.echo",
                        "version": "1.0.0",
                        "depends_on": [],
                        "arguments": {"text": "xin chào"},
                        "argument_sources": {"/text": {"kind": "msg_span", "ref": "msg_0001", "quote": "xin chào"}},
                    }
                ],
            }
        }
    )
    task, _turn, _result = rig.start(text="xin chào")
    return task, rig.store.outbox_rows(["QUEUED"])[0]


def _set_reconcile(rig, function):
    executor = rig.registry.resources.executor("test.echo")
    module = sys.modules[executor.__module__]
    module.reconcile = function


def test_h07_reconcile_restores_observation(rig):
    task, intent = _queue_echo(rig)
    _set_reconcile(rig, lambda arguments, context: {"status": "succeeded", "data": {"text": "xin chào", "length": 8}, "verification": {"status": "verified", "method": "readback"}})
    rig.harness.scheduler._mark_dispatching(intent)
    summary = rig.harness.recovery.run()
    assert intent["call_id"] in summary["reconciled"]
    observation = rig.store.get_observation(f"obs_reconcile_{intent['call_id']}")
    assert observation["data"] == {"text": "xin chào", "length": 8}
    assert rig.store.require_task(task["task_id"])["status"] == "READY"
    step = rig.store.steps_for_task(task["task_id"])[0]
    assert step["status"] == "SUCCEEDED"


def test_h07_still_running_keeps_task_waiting(rig):
    task, intent = _queue_echo(rig)
    _set_reconcile(rig, lambda arguments, context: {"status": "still_running"})
    rig.harness.scheduler._mark_dispatching(intent)
    summary = rig.harness.recovery.run()
    assert intent["call_id"] in summary["running"]
    assert rig.store.require_task(task["task_id"])["status"] == "WAITING_TOOL"


def test_h07_cancel_requires_acknowledgement(rig):
    rig.registry.resources.capabilities["test.slow_a"]["execution"]["timeout_ms"] = 5000
    call = {
        "proposal_id": "p1",
        "name": "test.slow_a",
        "version": "1.0.0",
        "depends_on": [],
        "arguments": {},
        "argument_sources": {},
    }
    rig.root.push({"decision": {"type": "call_tools", "calls": [call]}})
    task, _turn, _result = rig.start()
    intent = rig.store.outbox_rows(["QUEUED"])[0]
    rig.harness.scheduler._mark_dispatching(intent)
    rig.harness.cancel(task["task_id"])
    assert rig.store.require_task(task["task_id"])["status"] == "CANCELLING"
    assert rig.store.get_outbox(intent["call_id"])["status"] == "STOP_REQUESTED"
    rig.harness.recovery.acknowledge_stop(intent["call_id"])
    assert rig.store.require_task(task["task_id"])["status"] == "CANCELLED"
    assert rig.store.get_outbox(intent["call_id"])["status"] == "STOPPED"


def test_h07_pending_confirmation_expires_on_restart(rig):
    task, question = _start_confirmation(rig)
    expired = rig.harness.recovery.expire_pending_confirmations()
    assert expired
    assert rig.store.get_question(question["question_id"])["status"] == "cancelled"
    assert rig.store.require_task(task["task_id"])["status"] == "READY"
    proposal = rig.harness.permissions.by_question(question["question_id"])
    assert proposal["status"] == "expired"

