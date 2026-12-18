"""Composition root. Full catalog, fake executors, isolated journal by default."""
from pathlib import Path
import tempfile
import shutil


class VoiceSession:
    def __init__(self, root, *, sandbox=False):
        from model.asr.config import ASRConfig
        from model.asr.model import LocalWhisperASR
        from model.root.config import ModelConfig
        from model.root.model import LocalPredictor
        from runtime.clock import SystemClock
        from runtime.config import load_config
        from runtime.harness import Harness
        from runtime.registry import Registry
        from runtime.resources import ResourceRegistry
        from runtime.skills import SkillCompiler, SkillRegistry
        from runtime.store import Database
        from runtime.tasks import TaskStore
        self.temp = tempfile.TemporaryDirectory(prefix='jackagent-voice-')
        project = Path(self.temp.name)
        self.db = None
        self.harness = None
        try:
            shutil.copytree(root / 'resources', project / 'resources')
            shutil.copytree(root / 'skills', project / 'skills')
            resources = ResourceRegistry(project, project / 'data').load()
            compiler = SkillCompiler(resources)
            skills = SkillRegistry([compiler.compile_file(p) for p in
                sorted((project / 'skills').glob('*/SKILL.md')) if not p.parent.name.startswith('_')])
            # Fail before GPU load, unless explicit isolated sandbox requested.
            if not sandbox:
                skills.bootstrap_ok()
            registry = Registry(resources, skills)
            config = load_config(root / 'configs/runtime.json', project)
            config['resources']['mode'] = 'fake'
            self.asr = LocalWhisperASR(ASRConfig.load(root / 'configs/asr-whisper-small.json'), root)
            predictor = LocalPredictor(ModelConfig.load(root / 'configs/root-nemotron-mini-4b.json'), root,
                system_policy=(root / 'configs/root-system-policy.txt').read_text(encoding='utf-8'),
                context_limit=config['model']['context_limit_tokens'],
                max_new_tokens=config['model']['max_new_tokens'],
                adapter_path=str(root / 'model/checkpoints/v6-nemotron4b-qlora-002/adapter'))
            self.db = Database(project / 'data/journal.db')
            clock = SystemClock()
            self.store = TaskStore(self.db, clock)
            self.harness = Harness(store=self.store, registry=registry, clock=clock, config=config,
                predictor=predictor, project_root=str(project), enforce_bootstrap=not sandbox,
                token_counter=predictor.count_tokens)
        except Exception:
            self.close()
            raise

    def process(self, audio, target, emit):
        import uuid
        emit('TRANSCRIBING', 'Đang nhận dạng giọng nói', [])
        result = self.asr.transcribe(audio)
        text = result['text_raw']
        if not text.strip():
            raise ValueError('Không nhận được lời nói')
        emit('ANALYZING', 'Đang phân tích', [])
        self.harness.submit_turn(text, explicit_target=target,
            asr={'utterance_id': uuid.uuid4().hex, 'language': result['language'], 'confidence': None},
            auto_run=False)
        if self.harness.scheduler.pending():
            emit('CALLING_TOOL', 'Đang gọi tool sandbox', [])
            self.harness.pump()
        tasks = self.store.list_tasks()
        questions = [q for task in tasks for q in self.store.open_questions(task['task_id'])]
        notifications = self.harness.responses.pending()
        message = '\n'.join(q['text'] for q in questions) or '\n'.join(n['message'] for n in notifications)
        if not message:
            message = '\n'.join(f"{t['label']}: {t['status']}" for t in tasks)
        status = 'WAITING_USER' if questions else ('COMPLETED' if tasks and
            all(t['status'] == 'COMPLETED' for t in tasks) else 'IDLE')
        if any(t['status'] == 'FAILED' for t in tasks):
            status = 'ERROR'
        emit(status, message, questions)
        return message

    def close(self):
        if self.harness:
            self.harness.scheduler.close()
        if self.db:
            self.db.close()
        self.temp.cleanup()
