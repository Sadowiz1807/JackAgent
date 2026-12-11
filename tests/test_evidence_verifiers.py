"""H01/H02 regression: evidence must be bound to the criterion and terminal
state cannot abandon live work."""

import json

import pytest

from runtime.verifiers import verify_criterion
from tests.test_harness import ECHO_CALL


def _observation(**overrides):
    observation = {
        "id": "obs_1",
        "source": "audio.set_volume",
        "source_event_ids": ["evt_000010"],
        "observed_at": "2026-12-10T12:00:00.000Z",
        "revision": 5,
        "trust": "tool_output",
        "resource": {"key": "audio.output/speaker_main", "revision": 2},
        "verification": {
            "status": "verified",
            "method": "readback",
            "source_event_ids": ["evt_000010"],
        },
        "data": {"device_id": "speaker_main", "level_pct": 30},
    }
    observation.update(overrides)
    return observation


def _snapshot(observations):
    return {"task_id": "task_1", "task_revision": 10, "observations": observations}


def test_h01_wrong_value_rejected():
    criterion = {
        "criterion_id": "c1",
        "kind": "action_state",
        "verifier": {
            "kind": "observation",
            "resource_key": "audio.output/speaker_main",
            "pointer": "/level_pct",
            "equals": 60,
        },
    }
    result = verify_criterion(criterion, ["obs_1"], _snapshot([_observation()]))
    assert result.ok is False
    assert "!=" in result.reason


def test_h01_wrong_resource_rejected():
    criterion = {
        "criterion_id": "c1",
        "kind": "action_state",
        "verifier": {"kind": "observation", "resource_key": "audio.output/other", "pointer": "/level_pct", "equals": 30},
    }
    assert verify_criterion(criterion, ["obs_1"], _snapshot([_observation()])).ok is False


def test_h01_stale_revision_rejected():
    criterion = {
        "criterion_id": "c1",
        "kind": "action_state",
        "verifier": {"kind": "observation_provenance", "min_revision": 8},
    }
    result = verify_criterion(criterion, ["obs_1"], _snapshot([_observation()]))
    assert result.ok is False
    assert "stale" in result.reason


def test_h01_unrelated_verified_observation_rejected():
    unrelated = _observation(
        id="obs_other",
        source="test.write",
        resource={"key": "test.file/a.txt", "revision": 1},
        data={"path": "a.txt", "bytes": 3},
    )
    criterion = {
        "criterion_id": "c1",
        "kind": "action_state",
        "verifier": {"kind": "observation", "resource_key": "audio.output/speaker_main", "pointer": "/level_pct", "equals": 30},
    }
    assert verify_criterion(criterion, ["obs_other"], _snapshot([unrelated])).ok is False


def test_h01_citation_quote_must_exist_in_fetched_content():
    observation = _observation(
        id="obs_web",
        source="web.read",
        trust="web",
        resource={"key": "net.http", "revision": 0},
        data={
            "text": "Giá vàng hôm nay tăng.",
            "citation": {
                "source_ref": "https://example.test/gold",
                "fetched_at": "2026-12-10T12:00:00.000Z",
                "quote": "Giá vàng hôm nay tăng.",
            },
        },
    )
    criterion = {"criterion_id": "c1", "kind": "informational", "verifier": {"kind": "citation", "quote_contains": "giảm"}}
    assert verify_criterion(criterion, ["obs_web"], _snapshot([observation])).ok is False


def test_h01_url_only_citation_rejected():
    observation = _observation(
        id="obs_web",
        source="web.read",
        trust="web",
        resource={"key": "net.http", "revision": 0},
        data={"citation": {"source_ref": "https://example.test/gold", "fetched_at": "2026-12-10T12:00:00.000Z", "quote": "x"}},
    )
    criterion = {"criterion_id": "c1", "kind": "informational", "verifier": {"kind": "citation"}}
    result = verify_criterion(criterion, ["obs_web"], _snapshot([observation]))
    assert result.ok is False
    assert "content" in result.reason


def test_h01_finish_without_verifier_is_rejected(rig):
    criteria = [
        {
            "criterion_id": "c1",
            "text": "không có verifier",
            "required": True,
            "kind": "action_state",
            "verification": "readback",
        }
    ]
    task = rig.create_task(criteria=criteria)
    rig.store.commit(
        task["task_id"],
        "observation_recorded",
        {
            "id": "obs_no_verifier",
            "source": "test.echo",
            "source_event_ids": [rig.last_event(task["task_id"])["event_id"]],
            "observed_at": rig.clock.now_iso(),
            "revision": rig.store.require_task(task["task_id"])["revision"],
            "trust": "tool_output",
            "resource": {"key": "test.echo", "revision": 0},
            "verification": {"status": "verified", "method": "readback"},
            "data": {"text": "xin chào"},
        },
    )

    def decision(snapshot):
        return {
            "decision": {
                "type": "finish",
                "outcome": "success",
                "message": "xong",
                "criteria_results": [{"criterion_id": "c1", "status": "met", "evidence_refs": ["obs_no_verifier"]}],
            }
        }

    rig.root.push(decision)
    rig.root.push(decision)
    result = rig.advance(task, trigger_type="recovery")
    assert result["status"] == "failed"
    rejected = [event for event in rig.events(task["task_id"]) if event["type"] == "decision_rejected"]
    assert rejected[0]["payload"]["reason_code"] == "unsupported_success"


def test_h02_finish_with_pending_call_is_blocked(rig):
    rig.root.push({"decision": {"type": "call_tools", "calls": [dict(ECHO_CALL)]}})
    task, _turn, _result = rig.start(text="echo xin chào")
    with pytest.raises(Exception) as caught:
        rig.harness._assert_can_terminate(task["task_id"])
    assert "pending" in str(caught.value)


def test_h02_finish_with_open_question_is_blocked(rig):
    task = rig.create_task()
    rig.harness.questions.ask(
        task_id=task["task_id"],
        kind="business",
        purpose="missing_argument",
        text=f"{task['label']}: mức nào?",
        missing_fields=["/level_pct"],
        argument_context={"name": "audio.set_volume", "version": "1.0.0"},
    )
    with pytest.raises(Exception) as caught:
        rig.harness._assert_can_terminate(task["task_id"])
    assert "questions" in str(caught.value)
