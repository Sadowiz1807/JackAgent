import copy

import pytest

from contracts.schema import schema_errors, validate_schema
from contracts.serialize import arguments_hash, canonical_json, serialize_prompt, snapshot_id
from contracts.text import find_unique_span, normalize_text
from runtime.errors import HarnessError


def test_canonical_json_is_sorted_and_stable():
    assert canonical_json({"b": 1, "a": [2, 3]}) == '{"a":[2,3],"b":1}'
    assert canonical_json({"a": [2, 3], "b": 1}) == canonical_json({"b": 1, "a": [2, 3]})


def test_snapshot_id_excludes_only_top_level_field():
    snapshot = {"schema_version": "root-step/2.0", "task_id": "task_1", "snapshot_id": "snap_000000000000"}
    digest = snapshot_id(snapshot)
    other = dict(snapshot, snapshot_id="snap_111111111111")
    assert digest == snapshot_id(other)
    changed = dict(snapshot, task_id="task_2")
    assert snapshot_id(changed) != digest
    assert digest.startswith("snap_") and len(digest) == 17


def test_prompt_field_order(rig):
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    task, turn, _ = rig.start()
    prompt = serialize_prompt(rig.root.prompts[0])
    import json

    parsed = json.loads(prompt)
    assert list(parsed) == [
        "schema_version",
        "request_id",
        "task_id",
        "task_revision",
        "snapshot_id",
        "policy",
        "task",
        "skills",
        "capabilities",
        "observations",
        "retrieved_memory",
        "recent_steps",
        "latest_message",
        "budget",
        "trigger",
    ]


def test_root_step_schema_rejects_unknown_field(rig):
    rig.root.push({"decision": {"type": "report_blocked", "reason_code": "x", "message": "x", "missing_capabilities": [], "missing_resources": []}})
    rig.start()
    snapshot = copy.deepcopy(rig.root.prompts[0])
    validate_schema(snapshot, "root-step-2.0")
    snapshot["unexpected"] = True
    assert any("unexpected" in error for error in schema_errors(snapshot, "root-step-2.0"))


def test_root_decision_schema_variants(rig):
    base = {
        "schema_version": "root-decision/2.0",
        "request_id": "req_001",
        "task_id": "task_1",
        "task_revision": 1,
        "evidence_refs": [],
    }
    ask = dict(
        base,
        decision={
            "type": "ask_user",
            "question": {
                "text": "Tác vụ 1: mức nào?",
                "purpose": "missing_argument",
                "argument_context": {"name": "audio.set_volume", "version": "1.0.0"},
                "missing_fields": ["/level_pct"],
                "choices": [],
                "allow_free_text": True,
            },
        },
    )
    validate_schema(ask, "root-decision-2.0")
    blocked = dict(
        base,
        decision={
            "type": "report_blocked",
            "reason_code": "missing_capability",
            "message": "không có",
            "missing_capabilities": ["x"],
            "missing_resources": [],
        },
    )
    validate_schema(blocked, "root-decision-2.0")
    with pytest.raises(ValueError):
        validate_schema(dict(base, decision={"type": "unknown"}), "root-decision-2.0")


def test_text_helpers():
    assert normalize_text("  XIN CHÀO!!! ") == "  xin chào"
    assert find_unique_span("đặt 30 phần trăm", "30") == (4, 6)
    assert find_unique_span("a a", "a") is None


def test_arguments_hash_changes_with_arguments():
    assert arguments_hash({"a": 1}) == arguments_hash({"a": 1})
    assert arguments_hash({"a": 1}) != arguments_hash({"a": 2})


def test_event_schema_and_append_only(rig, tmp_path):
    from runtime.store import Database

    db = Database(tmp_path / "events.db")
    conn = db.conn
    conn.execute("BEGIN IMMEDIATE")
    conn.execute(
        "INSERT INTO events(event_id, task_id, type, revision_after, data) VALUES('evt_000001', 'task_1', 'task_created', 1, '{}')"
    )
    conn.execute("COMMIT")
    with pytest.raises(Exception):
        conn.execute("UPDATE events SET type = 'x' WHERE event_id = 'evt_000001'")
    with pytest.raises(Exception):
        conn.execute("DELETE FROM events WHERE event_id = 'evt_000001'")


def test_contract_fixtures_validate():
    import json
    from pathlib import Path

    fixtures = Path(__file__).resolve().parents[1] / "contracts" / "fixtures"
    mapping = {
        "root-step-2.0.json": "root-step-2.0",
        "root-decision-call-2.0.json": "root-decision-2.0",
        "root-decision-finish-2.0.json": "root-decision-2.0",
        "router-2.0.json": "router-2.0",
        "question-2.0.json": "question-2.0",
        "event-1.0.json": "event-1.0",
        "turn-segments-1.0.json": "turn-segments-1.0",
        "root-request-1.0.json": "root-request-1.0",
    }
    for name, schema in mapping.items():
        instance = json.loads((fixtures / name).read_text(encoding="utf-8"))
        validate_schema(instance, schema)
