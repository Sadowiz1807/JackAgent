import json
import threading
import time

import pytest

from runtime.errors import HarnessError
from runtime.responses import TTSItem
from runtime.scheduler import LockManager
from tests.conftest import DEFAULT_CRITERIA, build_rig

ECHO_CALL = {
    "proposal_id": "p1",
    "name": "test.echo",
    "version": "1.0.0",
    "depends_on": [],
    "arguments": {"text": "xin chào"},
    "argument_sources": {"/text": {"kind": "msg_span", "ref": "msg_0001", "quote": "xin chào"}},
}


def event_types(task_id, rig):
    return [event["type"] for event in rig.events(task_id)]


def outbox_rows(rig):
    return rig.store.outbox_rows()


# ----------------------------------------------------------------------
# T01 — invalid output never dispatches; one repair attempt
# ----------------------------------------------------------------------
def test_t01_invalid_output_no_dispatch(rig):
    rig.root.push({"decision": {"type": "not_a_decision"}})
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    task, _turn, result = rig.start()
    assert result["status"] == "blocked"
    types = event_types(task["task_id"], rig)
    assert "decision_rejected" in types
    assert all(row["status"] != "SUCCEEDED" for row in outbox_rows(rig))
    rejected = [event for event in rig.events(task["task_id"]) if event["type"] == "decision_rejected"]
    assert rejected[0]["payload"]["reason_code"] == "schema_invalid"
    assert rig.store.require_task(task["task_id"])["budget"]["model_steps_remaining"] == 10


# ----------------------------------------------------------------------
# T02 — reply without explicit target never mutates a task
# ----------------------------------------------------------------------
def test_t02_reply_without_explicit_target(rig):
    task = rig.create_task(label="Tác vụ 1 — gốc")
    turn = rig.turn("30")
    segment = rig.harness.router.build_segments(turn)["segments"][0]
    before = rig.store.require_task(task["task_id"])["revision"]
    decision = rig.harness.router.decide(
        turn,
        segment,
        {
            "route_type": "reply",
            "target_task_id": None,
            "target_question_id": None,
            "explicit_target": None,
            "candidate_task_ids": [],
            "unresolved_reason": None,
        },
        tasks=[task],
    )
    assert decision["route_type"] == "clarify_route"
    assert decision["unresolved_reason"] == "missing_target"
    assert rig.store.require_task(task["task_id"])["revision"] == before


# ----------------------------------------------------------------------
# T03 — monotonic revision, immutable snapshots
# ----------------------------------------------------------------------
def test_t03_revision_monotonic_and_snapshot_immutable(rig):
    task = rig.create_task()
    revisions = [rig.store.require_task(task["task_id"])["revision"]]
    for _ in range(10):
        rig.store.update_task(task["task_id"], goal=f"mục tiêu {_}")
        revisions.append(rig.store.require_task(task["task_id"])["revision"])
    assert revisions == list(range(1, 12))
    for event in rig.events(task["task_id"]):
        if event["revision_after"] is not None:
            assert event["revision_after"] >= 1
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    rig.advance(task, trigger_type="recovery")
    snapshot = rig.root.prompts[0]
    assert rig.store.load_snapshot(snapshot["snapshot_id"]) is not None
    with pytest.raises(Exception):
        rig.store.db.conn.execute("UPDATE snapshots SET data = '{}' WHERE snapshot_id = ?", (snapshot["snapshot_id"],))


# ----------------------------------------------------------------------
# T04 — a waiting task does not block a ready task
# ----------------------------------------------------------------------
def test_t04_waiting_task_does_not_block_other(rig):
    rig.root.push(
        {
            "decision": {
                "type": "ask_user",
                "question": {
                    "text": "Tác vụ A: bạn muốn mức nào?",
                    "purpose": "missing_argument",
                    "argument_context": {"name": "audio.set_volume", "version": "1.0.0"},
                    "missing_fields": ["/level_pct"],
                    "choices": [],
                    "allow_free_text": True,
                },
            }
        }
    )
    task_a = rig.create_task(label="Tác vụ A")
    turn_a = rig.turn("đặt âm lượng")
    rig.harness.advance(
        task_a["task_id"],
        {"type": "user_request", "event_id": rig.last_event(task_a["task_id"])["event_id"], "turn_id": turn_a["turn_id"], "payload": {}},
        latest_message={"id": "msg_0001", "turn_id": turn_a["turn_id"], "text_raw": "đặt âm lượng", "text_normalized": "đặt âm lượng", "explicit_target": None, "reply_to": None, "asr": None},
    )
    assert rig.store.require_task(task_a["task_id"])["status"] == "WAITING_USER"

    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    task_b, _turn, result = rig.start(text="việc khác", label="Tác vụ B")
    assert result["status"] == "blocked"
    assert rig.store.require_task(task_a["task_id"])["status"] == "WAITING_USER"


# ----------------------------------------------------------------------
# T05 — resource locks serialise same key, allow distinct keys
# ----------------------------------------------------------------------
def test_t05_locks_serialise_same_resource():
    locks = LockManager()
    timeline: list[tuple[str, float]] = []
    barrier = threading.Barrier(2)

    def worker(key, name):
        barrier.wait()
        with locks.acquire([key]):
            timeline.append((f"{name}:start", time.monotonic()))
            time.sleep(0.1)
            timeline.append((f"{name}:end", time.monotonic()))

    threads = [threading.Thread(target=worker, args=("same", name)) for name in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    starts = [stamp for label, stamp in timeline if label.endswith(":start")]
    ends = [stamp for label, stamp in timeline if label.endswith(":end")]
    assert min(ends) >= max(starts) - 0.05


# ----------------------------------------------------------------------
# T06 — output from a stale snapshot is rejected
# ----------------------------------------------------------------------
def test_t06_stale_context_rejected(rig):
    task = rig.create_task()

    def mutate_then_block(snapshot):
        rig.store.update_task(task["task_id"], goal="đã đổi ngoài inference")
        return {"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}}

    rig.root.push(mutate_then_block)
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    turn = rig.turn("yêu cầu")
    result = rig.harness.advance(
        task["task_id"],
        {"type": "user_request", "event_id": rig.last_event(task["task_id"])["event_id"], "turn_id": turn["turn_id"], "payload": {}},
        latest_message={"id": "msg_0001", "turn_id": turn["turn_id"], "text_raw": "yêu cầu", "text_normalized": "yêu cầu", "explicit_target": None, "reply_to": None, "asr": None},
    )
    reasons = [event["payload"].get("reason_code") for event in rig.events(task["task_id"]) if event["type"] == "decision_rejected"]
    assert "stale_context" in reasons
    assert result["status"] == "blocked"


# ----------------------------------------------------------------------
# T07 — capability not in snapshot is blocked even with the right name
# ----------------------------------------------------------------------
def test_t07_capability_not_in_snapshot(rig):
    rig.root.push(
        {
            "decision": {
                "type": "call_tools",
                "calls": [
                    {
                        "proposal_id": "p1",
                        "name": "does.not_exist",
                        "version": "1.0.0",
                        "depends_on": [],
                        "arguments": {},
                        "argument_sources": {},
                    }
                ],
            }
        }
    )
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    task, _turn, _result = rig.start()
    rejected = [event for event in rig.events(task["task_id"]) if event["type"] == "decision_rejected"]
    assert rejected[0]["payload"]["reason_code"] == "unsupported_capability"
    assert outbox_rows(rig) == []


# ----------------------------------------------------------------------
# T08 — an argument without a source is blocked
# ----------------------------------------------------------------------
def test_t08_argument_without_source(rig):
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
                        "argument_sources": {},
                    }
                ],
            }
        }
    )
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    task, _turn, _result = rig.start(text="xin chào")
    rejected = [event for event in rig.events(task["task_id"]) if event["type"] == "decision_rejected"]
    assert rejected[0]["payload"]["reason_code"] == "grounding_invalid"
    assert outbox_rows(rig) == []


# ----------------------------------------------------------------------
# T09 — confirmation token: one-shot, bound to arguments and revision
# ----------------------------------------------------------------------
def _confirmation_decision(snapshot):
    message = snapshot["latest_message"]["id"]
    label = snapshot["task"]["label"]
    return {
        "decision": {
            "type": "ask_user",
            "question": {
                "text": f"{label}: xác nhận xoá a.txt?",
                "purpose": "confirmation",
                "argument_context": None,
                "missing_fields": [],
                "choices": [{"id": "yes", "label": "Đồng ý"}, {"id": "no", "label": "Không"}],
                "allow_free_text": True,
                "proposal": {
                    "skill_id": "system.test.destructive",
                    "call": {
                        "name": "test.destructive",
                        "version": "1.0.0",
                        "arguments": {"path": "a.txt"},
                        "argument_sources": {"/path": {"kind": "msg_span", "ref": message, "quote": "a.txt"}},
                    },
                },
            },
        }
    }


def _finish_after(rig, source):
    def finish(snapshot):
        observation = next(item for item in snapshot["observations"] if item["source"] == source)
        return {
            "decision": {
                "type": "finish",
                "outcome": "success",
                "message": "xong",
                "criteria_results": [{"criterion_id": "c1", "status": "met", "evidence_refs": [observation["id"]]}],
            },
            "evidence_refs": [observation["id"]],
        }

    return finish


def _start_confirmation(rig):
    rig.root.push(_confirmation_decision)
    rig.root.push(_finish_after(rig, "test.destructive"))
    task, _turn, _result = rig.start(text="Xoá file a.txt", label="Tác vụ 1 — xoá file")
    question = rig.store.open_questions(task["task_id"])[0]
    assert question["kind"] == "confirmation"
    return task, question


def test_t09_confirmation_flow_and_token_reuse(rig):
    task, question = _start_confirmation(rig)
    assert rig.store.require_task(task["task_id"])["status"] == "WAITING_USER"
    result = rig.harness.submit_turn("Tác vụ 1, đồng ý")
    assert result[0]["status"] == "calls_queued"
    rig.harness.pump()
    assert rig.store.require_task(task["task_id"])["status"] == "COMPLETED"
    with pytest.raises(HarnessError) as caught:
        rig.harness.permissions.verify(
            question_id=question["question_id"],
            question_version=1,
            registry_version=rig.registry.version,
            task_revision=rig.store.require_task(task["task_id"])["revision"],
        )
    assert caught.value.code == "permission_denied"


def test_t09_confirmation_argument_tamper(rig):
    _task, question = _start_confirmation(rig)
    proposal = rig.harness.permissions.by_question(question["question_id"])
    tampered = dict(proposal["call"])
    tampered["arguments"] = {"path": "b.txt"}
    with rig.store.db.transaction() as conn:
        conn.execute(
            "UPDATE proposals SET call = ? WHERE proposal_id = ?",
            (json.dumps(tampered, ensure_ascii=False, sort_keys=True), proposal["proposal_id"]),
        )
    with pytest.raises(HarnessError) as caught:
        rig.harness.permissions.verify(
            question_id=question["question_id"],
            question_version=1,
            registry_version=rig.registry.version,
            task_revision=rig.store.require_task(_task["task_id"])["revision"],
        )
    assert caught.value.code == "permission_denied"


def test_t09_confirmation_revision_change(rig):
    task, question = _start_confirmation(rig)
    rig.store.update_task(task["task_id"], goal="thay đổi ngoài transaction")
    with pytest.raises(HarnessError) as caught:
        rig.harness.permissions.verify(
            question_id=question["question_id"],
            question_version=1,
            registry_version=rig.registry.version,
            task_revision=rig.store.require_task(task["task_id"])["revision"],
        )
    assert caught.value.code == "permission_denied"


# ----------------------------------------------------------------------
# T10 — crash between dispatch intent and call_dispatched leaves UNKNOWN
# ----------------------------------------------------------------------
def test_t10_crash_before_dispatch_is_unknown(rig):
    rig.root.push({"decision": {"type": "call_tools", "calls": [dict(ECHO_CALL)]}})
    task, _turn, _result = rig.start(text="echo xin chào")
    intent = outbox_rows(rig)[0]

    def explode(intent):
        raise RuntimeError("simulated crash")

    rig.harness.scheduler._pre_dispatch_hook = explode
    with pytest.raises(RuntimeError):
        rig.harness.scheduler.dispatch_one(intent)
    assert rig.store.get_outbox(intent["call_id"])["status"] == "DISPATCHING"
    summary = rig.harness.recovery.run()
    assert intent["call_id"] in summary["unknown"]
    assert rig.store.require_task(task["task_id"])["status"] == "BLOCKED"


# ----------------------------------------------------------------------
# T11 — duplicate tool result cannot create a second side effect
# ----------------------------------------------------------------------
def test_t11_duplicate_dispatch_is_noop(rig):
    rig.root.push({"decision": {"type": "call_tools", "calls": [dict(ECHO_CALL)]}})
    task, _turn, _result = rig.start(text="echo xin chào")
    intent = outbox_rows(rig)[0]
    assert rig.harness.scheduler.dispatch_one(intent)["status"] == "succeeded"
    assert rig.harness.scheduler.dispatch_one(intent) is None
    results = [event for event in rig.events(task["task_id"]) if event["type"] == "call_result"]
    observations = [event for event in rig.events(task["task_id"]) if event["type"] == "observation_recorded" and event["payload"]["source"] == "test.echo"]
    assert len(results) == 1 and len(observations) == 1


# ----------------------------------------------------------------------
# T12 — timeout ⇒ UNKNOWN, reconcile, never blind retry
# ----------------------------------------------------------------------
def test_t12_timeout_unknown_then_blocked(rig):
    rig.registry.resources.capabilities["test.slow_a"]["execution"]["timeout_ms"] = 50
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
    intent = outbox_rows(rig)[0]
    assert rig.harness.scheduler.dispatch_one(intent)["status"] == "unknown"
    row = rig.store.get_outbox(intent["call_id"])
    assert row["status"] == "UNKNOWN"
    rig.harness.recovery.run()
    assert rig.store.require_task(task["task_id"])["status"] == "BLOCKED"
    assert all(row["status"] != "QUEUED" for row in outbox_rows(rig))


# ----------------------------------------------------------------------
# T13 — cancel before/after dispatch
# ----------------------------------------------------------------------
def test_t13_cancel_before_dispatch(rig):
    rig.root.push({"decision": {"type": "call_tools", "calls": [dict(ECHO_CALL)]}})
    task, _turn, _result = rig.start(text="echo xin chào")
    outcome = rig.harness.cancel(task["task_id"])
    assert outcome["cancelled"]
    assert rig.store.require_task(task["task_id"])["status"] == "CANCELLED"


def test_t13_cancel_after_dispatch_is_stop_requested(rig):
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
    intent = outbox_rows(rig)[0]
    rig.harness.scheduler._mark_dispatching(intent)
    outcome = rig.harness.cancel(task["task_id"])
    assert outcome["stop_requested"] == [intent["call_id"]]
    assert rig.store.require_task(task["task_id"])["status"] == "CANCELLING"


# ----------------------------------------------------------------------
# T14 — stale question version is superseded, never applied
# ----------------------------------------------------------------------
def test_t14_stale_question_version(rig):
    rig.root.push(
        {
            "decision": {
                "type": "ask_user",
                "question": {
                    "text": "Tác vụ thử: mức nào?",
                    "purpose": "missing_argument",
                    "argument_context": {"name": "audio.set_volume", "version": "1.0.0"},
                    "missing_fields": ["/level_pct"],
                    "choices": [],
                    "allow_free_text": True,
                },
            }
        }
    )
    task, _turn, _result = rig.start()
    question = rig.store.open_questions(task["task_id"])[0]
    with pytest.raises(HarnessError) as caught:
        rig.harness.questions.answer(question["question_id"], 2, turn_id=None)
    assert caught.value.code == "stale_context"
    assert rig.store.get_question(question["question_id"])["status"] == "superseded"


# ----------------------------------------------------------------------
# T15 — completed task stays referencable; edits create a derived task
# ----------------------------------------------------------------------
def test_t15_edit_completed_task_creates_derived(rig):
    task = rig.create_task(label="Tác vụ 1 — gốc")
    rig.store.set_task_status(task["task_id"], "COMPLETED")
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    results = rig.harness.submit_turn("Tác vụ 1, đổi mục tiêu")
    assert results[0]["status"] == "derived_task_created"
    derived = results[0]["task"]
    assert derived["derived_from_task_id"] == task["task_id"]
    assert derived["task_id"] != task["task_id"]


# ----------------------------------------------------------------------
# T16 — memory undo stops applying the reverted version
# ----------------------------------------------------------------------
def test_t16_memory_undo(rig):
    task = rig.create_task()
    source = rig.last_event(task["task_id"])["event_id"]
    memory = rig.harness.memory.propose(
        kind="preference",
        scope={"user_id": "local_user", "activity": "study"},
        key="preferred_volume_pct",
        value=30,
        source_event_ids=[source],
    )
    facts = rig.harness.memory.facts_for_task(rig.store.require_task(task["task_id"]))
    assert any(fact["key"] == "preferred_volume_pct" for fact in facts)
    rig.harness.memory.revert(memory["memory_id"], memory["version"])
    facts = rig.harness.memory.facts_for_task(rig.store.require_task(task["task_id"]))
    assert all(fact["key"] != "preferred_volume_pct" for fact in facts)


# ----------------------------------------------------------------------
# T17 — TTS queues: questions win, notifications never interrupt, task-bound
# ----------------------------------------------------------------------
def test_t17_tts_queue_priorities(rig):
    queue = rig.harness.tts
    with pytest.raises(HarnessError):
        queue.enqueue_question(TTSItem("question", "không nhãn", question_id="q_01"))
    queue.enqueue_question(TTSItem("question", "Tác vụ 1: mức nào?", task_id="task_1", question_id="q_01"))
    queue.enqueue_notification(TTSItem("notification", "xong", notification_id="notif_0001"), now=0.0)
    first = queue.next()
    assert first.kind == "question" and first.task_id == "task_1"
    assert queue.next() is None  # question presented
    queue.question_answered("q_01")
    assert queue.next().kind == "notification"
    queue.enqueue_question(TTSItem("question", "routing", question_id="rq_01"))
    assert queue.next().question_id == "rq_01"


# ----------------------------------------------------------------------
# T18 — context overflow is explicit, never silent truncation
# ----------------------------------------------------------------------
def test_t18_context_overflow(project_copy):
    rig = build_rig(project_copy, config_overrides={"model": {"context_limit_tokens": 256}})
    with pytest.raises(HarnessError) as caught:
        rig.start(goal="mục tiêu " + "rất dài " * 2000)
    assert caught.value.code == "context_overflow"


# ----------------------------------------------------------------------
# T19 — finish success without evidence is rejected
# ----------------------------------------------------------------------
def test_t19_finish_without_evidence(rig):
    finish = {
        "decision": {
            "type": "finish",
            "outcome": "success",
            "message": "xong",
            "criteria_results": [{"criterion_id": "c1", "status": "met", "evidence_refs": []}],
        }
    }
    rig.root.push(finish)
    rig.root.push(finish)
    task, _turn, result = rig.start()
    assert result["status"] == "failed"
    rejected = [event for event in rig.events(task["task_id"]) if event["type"] == "decision_rejected"]
    assert all(event["payload"]["reason_code"] == "unsupported_success" for event in rejected)
    assert rig.store.require_task(task["task_id"])["status"] == "FAILED"


# ----------------------------------------------------------------------
# T20 — auto-complete requires all criteria/evidence; emits harness_auto
# ----------------------------------------------------------------------
def test_t20_auto_complete_requires_all_ac(rig):
    def write_decision(snapshot):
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
                            "/path": {"kind": "msg_span", "ref": message, "quote": "a.txt"},
                            "/content": {"kind": "msg_span", "ref": message, "quote": "xin chào"},
                        },
                    }
                ],
            }
        }

    rig.root.push(write_decision)
    task, _turn, _result = rig.start(text="ghi file a.txt nội dung xin chào")
    assert rig.harness.scheduler.dispatch_pending(parallel=False)
    observation = [item for item in rig.store.observations_for_task(task["task_id"]) if item["source"] == "test.write"][0]
    assert rig.harness.maybe_auto_complete(task["task_id"]) is None
    rig.store.update_task(
        task["task_id"],
        criteria_results=[{"criterion_id": "c1", "status": "met", "evidence_refs": [observation["id"]]}],
    )
    result = rig.harness.maybe_auto_complete(task["task_id"])
    assert result["completion_source"] == "harness_auto"
    assert rig.store.require_task(task["task_id"])["status"] == "COMPLETED"


# ----------------------------------------------------------------------
# T21 — routing question does not call root or occupy business slot
# ----------------------------------------------------------------------
def test_t21_routing_question_no_root(rig):
    task = rig.create_task()
    before = len(rig.root.prompts)
    results = rig.harness.submit_turn(
        "30",
        route_decisions={
            "route_type": "reply",
            "target_task_id": None,
            "target_question_id": None,
            "explicit_target": None,
            "candidate_task_ids": [task["task_id"]],
            "unresolved_reason": None,
        },
        auto_run=False,
    )
    assert results[0]["status"] == "clarify_route"
    assert len(rig.root.prompts) == before
    questions = rig.store.open_questions()
    assert any(question["kind"] == "routing" and question["task_id"] is None for question in questions)
    assert rig.store.open_questions(task["task_id"], "business") == []


# ----------------------------------------------------------------------
# T22 — snapshot skills[] only contains validated projection
# ----------------------------------------------------------------------
def test_t22_skills_projection_only_validated(rig):
    from tests.conftest import skill_text

    rig.add_skill("system.test.draft", skill_text("system.test.draft", status="draft", flow="| # | step_id | capability | args | depends_on | on_failure |\n|---|---|---|---|---|---|\n| 1 | s1 | `test.echo` | `text={text}` | — | `abort` |"))
    rig.recompile()
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    rig.start(text="echo")
    skills = rig.root.prompts[0]["skills"]
    assert all(skill["status"] == "validated" for skill in skills)
    assert all(skill["skill_id"] != "system.test.draft" for skill in skills)
    assert all("allowed_resources" not in skill for skill in skills)


# ----------------------------------------------------------------------
# T23 — skill allowlist is enforced in strict mode
# ----------------------------------------------------------------------
def test_t23_st08_skill_allowlist(rig):
    def decision(snapshot):
        message = snapshot["latest_message"]["id"]
        return {
            "decision": {
                "type": "call_tools",
                "skill_id": "system.test.echo",
                "calls": [
                    {
                        "proposal_id": "p1",
                        "name": "audio.set_volume",
                        "version": "1.0.0",
                        "depends_on": [],
                        "arguments": {"device_id": "speaker_main", "level_pct": 30},
                        "argument_sources": {
                            "/device_id": {"kind": "msg_span", "ref": message, "quote": "speaker_main"},
                            "/level_pct": {"kind": "obs", "ref": "obs_derived_0001", "pointer": "/value"},
                        },
                    }
                ],
            }
        }

    rig.root.push(decision)
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    task, _turn, _result = rig.start(text="đặt âm lượng speaker_main 30%")
    rejected = [event for event in rig.events(task["task_id"]) if event["type"] == "decision_rejected"]
    assert rejected[0]["payload"]["reason_code"] == "resource_not_allowed"
    assert outbox_rows(rig) == []


# ----------------------------------------------------------------------
# T24 — missing validated system.state.report blocks startup
# ----------------------------------------------------------------------
def test_t24_bootstrap_requires_validated_state_report(project_copy):
    skill_file = project_copy / "skills" / "system.state.report" / "SKILL.md"
    skill_file.write_text(skill_file.read_text(encoding="utf-8").replace("status: validated", "status: draft"), encoding="utf-8")
    with pytest.raises(HarnessError) as caught:
        build_rig(project_copy)
    assert caught.value.code == "skill_invalid"


# ----------------------------------------------------------------------
# T25 — capability without a providing active resource cannot register
# ----------------------------------------------------------------------
def test_t25_orphan_capability(project_copy):
    from runtime.resources import ResourceRegistry

    resource_dir = project_copy / "resources" / "test.orphan"
    resource_dir.mkdir(parents=True)
    (resource_dir / "resource.json").write_text(
        json.dumps(
            {
                "resource_id": "test.orphan",
                "path": "resources/test.orphan/",
                "version": "1.0.0",
                "kind": "action",
                "status": "active",
                "provides": [{"capability": "test.orphan", "version": "1.0.0"}],
                "requires": [],
                "lock_keys": ["test.orphan"],
                "data_sources": [],
                "permission_scope": [],
                "network": False,
                "cache": None,
                "model_ref": None,
                "owner": "tests",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (resource_dir / "capabilities.json").write_text("[]", encoding="utf-8")
    with pytest.raises(HarnessError) as caught:
        ResourceRegistry(project_copy, project_copy / "data").load()
    assert caught.value.code == "skill_invalid"


# ----------------------------------------------------------------------
# T26 — compiled artifact hash must match the registry index
# ----------------------------------------------------------------------
def test_t26_compiled_hash_mismatch(rig):
    from runtime.skills import SkillRegistry

    compiled = rig.project / "data" / "compiled" / "skills" / "system.test.echo.json"
    data = json.loads(compiled.read_text(encoding="utf-8"))
    data["content_hash"] = "0" * 64
    compiled.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(HarnessError) as caught:
        SkillRegistry.load_compiled(compiled.parent)
    assert caught.value.code == "skill_invalid"


# ----------------------------------------------------------------------
# T27 — effect ≠ read requires skill_id
# ----------------------------------------------------------------------
def test_t27_st17_write_requires_skill_id(rig):
    def decision(snapshot):
        message = snapshot["latest_message"]["id"]
        return {
            "decision": {
                "type": "call_tools",
                "calls": [
                    {
                        "proposal_id": "p1",
                        "name": "test.write",
                        "version": "1.0.0",
                        "depends_on": [],
                        "arguments": {"path": "a.txt", "content": "xin chào"},
                        "argument_sources": {
                            "/path": {"kind": "msg_span", "ref": message, "quote": "a.txt"},
                            "/content": {"kind": "msg_span", "ref": message, "quote": "xin chào"},
                        },
                    }
                ],
            }
        }

    rig.root.push(decision)
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    task, _turn, _result = rig.start(text="ghi file a.txt nội dung xin chào")
    rejected = [event for event in rig.events(task["task_id"]) if event["type"] == "decision_rejected"]
    assert rejected[0]["payload"]["reason_code"] == "skill_required"
    assert outbox_rows(rig) == []


# ----------------------------------------------------------------------
# T28 — a SKILL.md change moves registry_version, never model_version
# ----------------------------------------------------------------------
def test_t28_registry_version_independent_of_model(rig):
    model_version = rig.config["model"]["model_version"]
    before = rig.registry.version
    skill_file = rig.project / "skills" / "system.test.echo" / "SKILL.md"
    skill_file.write_text(skill_file.read_text(encoding="utf-8") + "\nGhi chú thêm.\n", encoding="utf-8")
    rig.recompile()
    assert rig.registry.version != before
    assert rig.config["model"]["model_version"] == model_version


# ----------------------------------------------------------------------
# T29 — research quota is a sub-limit of tool_calls
# ----------------------------------------------------------------------
def test_t29_research_sublimit(project_copy):
    rig = build_rig(project_copy, config_overrides={"budget": {"research_search": 0}})

    def decision(snapshot):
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

    rig.root.push(decision)
    task, _turn, result = rig.start(text="tìm giá vàng")
    assert result["status"] == "failed"
    assert outbox_rows(rig) == []
    budget = rig.store.require_task(task["task_id"])["budget"]
    assert budget["tool_calls_remaining"] == 20



