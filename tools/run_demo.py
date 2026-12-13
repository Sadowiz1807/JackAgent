"""End-to-end Harness demo with a deterministic rule-based root.

The demo runs against a *sandbox copy* of ``tests/fixtures/project`` so it never
touches the real project skills/resources.  It exercises: intake → routing →
snapshot/request metadata → validation/grounding → permission gate → outbox →
executor → observations → finish evidence → notification/TTS.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from runtime.clock import FixedClock  # noqa: E402
from runtime.config import load_config  # noqa: E402
from runtime.harness import Harness  # noqa: E402
from runtime.registry import Registry  # noqa: E402
from runtime.store import Database  # noqa: E402
from runtime.tasks import TaskStore  # noqa: E402
from tools.compile_skills import compile_project  # noqa: E402


class RuleRoot:
    """Tiny deterministic policy used only for the demo (not a trained model)."""

    def __init__(self) -> None:
        self.calls = 0

    def predict(self, prompt: str) -> dict:
        self.calls += 1
        snapshot = json.loads(prompt)
        request_id = snapshot["request_id"]
        task_id = snapshot["task_id"]
        revision = snapshot["task_revision"]
        observations = {item["id"]: item for item in snapshot["observations"]}
        base = {
            "schema_version": "root-decision/2.0",
            "request_id": request_id,
            "task_id": task_id,
            "task_revision": revision,
            "evidence_refs": [],
        }

        listed = [item for item in observations.values() if item["source"] == "audio.list_outputs"]
        volume = [item for item in observations.values() if item["source"] == "audio.set_volume"]
        derived = [item for item in observations.values() if item["source"] == "parameter_normalizer"]

        if volume:
            observation = volume[-1]
            return {
                **base,
                "decision": {
                    "type": "finish",
                    "outcome": "success",
                    "message": f"{snapshot['task']['label']}: đã đặt âm lượng và đọc lại đúng.",
                    "criteria_results": [
                        {"criterion_id": "c1", "status": "met", "evidence_refs": [observation["id"]]}
                    ],
                },
                "evidence_refs": [observation["id"]],
            }

        if listed and derived:
            device = listed[-1]
            number = derived[-1]
            return {
                **base,
                "decision": {
                    "type": "call_tools",
                    "skill_id": "system.test.volume",
                    "calls": [
                        {
                            "proposal_id": "p1",
                            "name": "audio.set_volume",
                            "version": "1.0.0",
                            "depends_on": [],
                            "arguments": {
                                "device_id": "speaker_main",
                                "level_pct": int(number["data"]["value"]),
                            },
                            "argument_sources": {
                                "/device_id": {"kind": "obs", "ref": device["id"], "pointer": "/default_id"},
                                "/level_pct": {"kind": "obs", "ref": number["id"], "pointer": "/value"},
                            },
                        }
                    ],
                },
                "evidence_refs": [device["id"], number["id"]],
            }

        return {
            **base,
            "decision": {
                "type": "call_tools",
                "calls": [
                    {
                        "proposal_id": "p1",
                        "name": "audio.list_outputs",
                        "version": "1.0.0",
                        "depends_on": [],
                        "arguments": {},
                        "argument_sources": {},
                    }
                ],
            },
            "evidence_refs": [],
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Harness sandbox demo")
    parser.add_argument("--workdir", default="data/demo_project", help="sandbox project copy")
    parser.add_argument("--keep", action="store_true", help="keep previous sandbox state")
    parser.add_argument("--embedding-config", help="local embedding model config for capability retrieval")
    args = parser.parse_args(argv)

    workdir = Path(args.workdir)
    if not workdir.is_absolute():
        workdir = PROJECT_ROOT / workdir
    if workdir.exists() and not args.keep:
        shutil.rmtree(workdir)
    if not workdir.exists():
        shutil.copytree(PROJECT_ROOT / "tests" / "fixtures" / "project", workdir)

    compile_project(workdir)
    registry = Registry.build(workdir, compiled_dir=workdir / "data" / "compiled" / "skills")
    db_path = workdir / "data" / "journal.db"
    if db_path.exists() and not args.keep:
        db_path.unlink()
    clock = FixedClock()
    store = TaskStore(Database(db_path), clock)
    config = load_config(None, workdir)
    config["resources"]["mode"] = "fake"
    config["model"]["model_version"] = "rule-demo/0.0.1"
    predictor = RuleRoot()
    embedding = None
    if args.embedding_config:
        from model.embedding import EmbeddingConfig, LocalEmbedder
        embedding = LocalEmbedder(EmbeddingConfig.load(args.embedding_config), PROJECT_ROOT)
    harness = Harness(
        store=store,
        registry=registry,
        clock=clock,
        config=config,
        predictor=predictor,
        project_root=str(workdir),
        capability_embedding=embedding,
    )
    task_spec = {
        "label": "Tác vụ 1 — đặt âm lượng",
        "goal": "Đặt âm lượng loa chính theo mức người dùng chọn.",
        "criteria": [
            {
                "criterion_id": "c1",
                "text": "Âm lượng loa chính bằng 30%.",
                "required": True,
                "kind": "action_state",
                "verification": "readback",
                "verifier": {
                    "kind": "observation",
                    "resource_key": "audio.output/speaker_main",
                    "pointer": "/level_pct",
                    "equals": 30,
                },
            }
        ],
    }
    results = harness.submit_turn(
        "Đặt âm lượng loa chính 30%",
        route_decisions={"route_type": "new_task", "target_task_id": None, "explicit_target": None},
        task_spec=task_spec,
    )
    task = harness.store.list_tasks()[0]

    print("=== demo result ===")
    print(f"model calls: {predictor.calls}")
    print(f"task: {task['task_id']} {task['status']} revision={task['revision']} source={task['completion_source']}")
    print(f"criteria: {json.dumps(task['criteria_results'], ensure_ascii=False)}")
    print(f"budget: {json.dumps(task['budget'], ensure_ascii=False)}")
    print("events:")
    for event in store.log.for_task(task["task_id"]):
        print(f"  {event['event_id']} {event['type']} rev={event['revision_after']}")
    print("observations:")
    for observation in store.observations_for_task(task["task_id"]):
        print(f"  {observation['id']} {observation['source']} {json.dumps(observation['data'], ensure_ascii=False)}")
    print("notifications:")
    for notification in harness.responses.pending():
        print(f"  {notification['notification_id']} {notification['outcome']}: {notification['message']}")
    volume_file = workdir / "data" / "fixture_volume.json"
    if volume_file.exists():
        print(f"fixture volume state: {volume_file.read_text(encoding='utf-8')}")
    return 0 if task["status"] == "COMPLETED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
