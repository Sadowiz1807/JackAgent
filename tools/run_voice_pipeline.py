"""Voice/audio -> local ASR -> Harness -> Nemotron -> sandbox call tool.

Runs against a disposable copy of resources/skills with fake executor mode.
No OS microphone, network tool or user file is modified; bootstrap is disabled
only for this sandbox because production skills remain draft pending user review.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from model.asr.config import ASRConfig
from model.asr.model import LocalWhisperASR
from model.root.config import ModelConfig
from model.root.model import LocalPredictor
from runtime.config import load_config
from runtime.harness import Harness
from runtime.registry import Registry
from runtime.resources import ResourceRegistry
from runtime.skills import SkillCompiler, SkillRegistry
from runtime.store import Database
from runtime.tasks import TaskStore
from runtime.clock import FixedClock

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / 'model/checkpoints/v6-nemotron4b-qlora-002/adapter'


def run(audio_path, output_dir):
    audio_path = Path(audio_path)
    if not audio_path.is_absolute():
        audio_path = ROOT / audio_path
    out = Path(output_dir)
    if not out.is_absolute():
        out = ROOT / out
    out.mkdir(parents=True, exist_ok=False)
    # Disposable sandbox project: only the resource this scenario needs. The
    # snapshot still lists every public capability of the sandbox (no ranking).
    project = out / 'project'
    project.mkdir()
    (project / 'resources' / 'system.state').parent.mkdir(parents=True)
    shutil.copytree(ROOT / 'resources' / 'system.state', project / 'resources' / 'system.state',
                    ignore=shutil.ignore_patterns('__pycache__'))
    (project / 'skills').mkdir()
    resources = ResourceRegistry(project, project / 'data').load()
    skills = SkillRegistry([])
    compiled_dir = project / 'data' / 'compiled' / 'skills'
    skills.dump(compiled_dir)
    registry = Registry(resources, skills)

    asr = LocalWhisperASR(ASRConfig.load(ROOT / 'configs/asr-whisper-small.json'), ROOT)
    asr_result = asr.transcribe(audio_path)
    transcript = asr_result['text_raw']
    (out / 'asr.json').write_text(json.dumps(asr_result, ensure_ascii=False, indent=2), encoding='utf-8')

    config = load_config(ROOT / 'configs/runtime.json', project)
    config['resources']['mode'] = 'fake'
    config['model']['context_limit_tokens'] = 4096
    config['model']['max_new_tokens'] = 384
    policy = (ROOT / 'configs/root-system-policy.txt').read_text(encoding='utf-8')
    model_config = ModelConfig.load(ROOT / 'configs/root-nemotron-mini-4b.json')
    predictor = LocalPredictor(model_config, ROOT, system_policy=policy,
                               context_limit=4096, max_new_tokens=384, adapter_path=str(ADAPTER))
    # Token budget uses the actual Nemotron tokenizer, including system policy.
    token_counter = predictor.count_tokens

    db = Database(project / 'data' / 'journal.db')
    store = TaskStore(db, FixedClock())
    harness = Harness(
        store=store, registry=registry, clock=store.clock, config=config,
        predictor=predictor, project_root=str(project), enforce_bootstrap=False,
        token_counter=token_counter,
    )
    criteria = [{
        'criterion_id': 'c1',
        'text': 'Đọc được thông tin trạng thái máy từ sandbox.',
        'required': True,
        'kind': 'action_state',
        'verification': 'readback',
        'verifier': {'kind': 'observation', 'resource_key': 'system.state',
                     'pointer': '/platform', 'equals': 'Test'},
    }]
    label = 'Tác vụ 1 — kiểm tra trạng thái máy tính'
    try:
        result = harness.submit_turn(
            transcript,
            route_decisions={'route_type': 'new_task', 'target_task_id': None, 'explicit_target': None},
            task_spec={'label': label, 'goal': transcript, 'criteria': criteria},
            auto_run=False,
        )
        task = store.list_tasks()[0]
        # Execute exactly the queued sandbox call once; do not let the small distilled
        # model loop on repeated read requests during this pipeline smoke test.
        dispatched = harness.scheduler.dispatch_pending(parallel=False)
        auto = harness.maybe_auto_complete(task['task_id'])
        task = store.require_task(task['task_id'])
        events = store.log.for_task(task['task_id'])
        snapshots = []
        for event in events:
            if event['type'] in {'call_tool', 'call_queued', 'call_dispatched', 'call_result', 'observation_recorded'}:
                snapshots.append({'type': event['type'], 'event_id': event['event_id'], 'payload': event['payload']})
        observations = store.observations_for_task(task['task_id'])
        summary = {
            'audio_path': str(audio_path), 'transcript': transcript,
            'asr': {k: asr_result[k] for k in ('model_id', 'revision', 'device', 'compute_type', 'decode_seconds', 'language')},
            'model_version': config['model']['model_version'],
            'registry_version': registry.version,
            'task_id': task['task_id'], 'task_status': task['status'],
            'events': [{'type': e['type'], 'event_id': e['event_id']} for e in events],
            'observations': observations, 'call_trace': snapshots,
            'dispatched': dispatched, 'auto_complete': auto,
            'sandbox': True, 'sandbox_mode': 'fake', 'bootstrap_enforced': False,
        }
        (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
        if hasattr(sys.stdout, 'reconfigure'):
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return summary
    finally:
        harness.scheduler.close()
        db.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--audio', default='tests/fixtures/audio/read_system_vi.mp3')
    parser.add_argument('--output', default='data/runs/voice_pipeline_demo')
    args = parser.parse_args()
    run(args.audio, args.output)
