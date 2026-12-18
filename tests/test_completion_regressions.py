import json
from pathlib import Path

from runtime.resources import ResourceContext
from runtime.resources import ResourceRegistry

PROJECT = Path(__file__).resolve().parents[1]


def test_predictor_json_decode_error_is_schema_invalid_with_repair(rig):
    rig.root.push(json.JSONDecodeError("Expecting value", "", 0))
    rig.root.push({
        "decision": {
            "type": "report_blocked",
            "reason_code": "x",
            "message": "x",
            "missing_capabilities": [],
            "missing_resources": [],
        }
    })
    task, _turn, result = rig.start()
    assert result["status"] == "blocked"
    rejected = [e for e in rig.events(task["task_id"]) if e["type"] == "decision_rejected"]
    assert rejected[0]["payload"]["reason_code"] == "schema_invalid"
    assert "not JSON" in rejected[0]["payload"]["message"]


def test_audio_level_reconcile_reads_without_writing(monkeypatch):
    registry = ResourceRegistry(PROJECT, PROJECT / "data").load()
    context = ResourceContext(PROJECT, PROJECT / "data", {"mode": "real"})
    module_name = registry.executor("audio.set_volume").__module__
    module = __import__(module_name, fromlist=["reconcile"])
    monkeypatch.setattr(module.os, "name", "nt")
    monkeypatch.setattr(module, "_set_windows", lambda *_a: (_ for _ in ()).throw(AssertionError("must not write")))
    monkeypatch.setattr(module, "_get_windows", lambda: 35)
    assert module.reconcile({"device_id": "speaker_main", "level_pct": 99}, context) == {
        "status": "succeeded",
        "level_pct": 35,
    }
