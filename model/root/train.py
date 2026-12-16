"""QLoRA training for the root decision model (SM Qwen3-1.7B).

Training is deliberately separate from the agent Harness.  It accepts only
root-sft/2.0 records with explicit ACCEPTED review and ``train_eligible=true``;
it never imports runtime/ or distill/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from contracts.schema import validate_schema
from contracts.serialize import serialize_canonical, serialize_prompt
from model.root.config import ModelConfig

SYSTEM_POLICY_MIN = 32
ARTIFACT_FORMAT = 'root-sft-artifact/1.0'


def _valid_review_time(value):
    from datetime import datetime
    try:
        datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError) as exc:
        raise ValueError('reviewed_at must be an ISO-8601 timestamp') from exc


def sha256_file(path):
    hasher = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            hasher.update(chunk)
    return hasher.hexdigest()


def digest_record(record):
    return hashlib.sha256(
        json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
    ).hexdigest()


def encode_training_record(record, tokenizer, max_length):
    prompt=tokenizer.apply_chat_template(record['prompt'],tokenize=False,
                                        add_generation_prompt=True,enable_thinking=False)
    completion=record['completion']
    if len(completion)!=1 or completion[0]['role']!='assistant':
        raise ValueError('one assistant decision target required')
    # Encode separately to establish an exact mask boundary without token-offset guessing.
    prefix=tokenizer.encode(prompt,add_special_tokens=False)
    target=tokenizer.encode(completion[0]['content'],add_special_tokens=False)
    if not target or tokenizer.eos_token_id is None:
        raise ValueError('nonempty target and EOS required')
    target=target+[tokenizer.eos_token_id]
    ids=prefix+target
    if len(ids)>max_length:
        raise ValueError('sequence exceeds profile; no silent truncation')
    return {'input_ids':ids,'attention_mask':[1]*len(ids),'labels':[-100]*len(prefix)+target}


def validate_training_records(records: Iterable[dict], system_policy: str, *, required_split='train') -> list[dict]:
    if not isinstance(system_policy, str) or len(system_policy.strip()) < SYSTEM_POLICY_MIN:
        raise ValueError('explicit system policy required')
    validated = []
    for record in records:
        if record.get('dataset_version') != 'root-sft/2.0':
            raise ValueError('unsupported dataset version')
        review = record.get('review') or {}
        if review.get('status') != 'ACCEPTED' or not review.get('reviewer') or not review.get('reviewed_at'):
            raise ValueError('explicit human ACCEPTED review required')
        _valid_review_time(review['reviewed_at'])
        provenance = record.get('provenance') or {}
        if provenance.get('source') in {'mock_fixture', 'fixture', 'mock', 'diagnostic'}:
            raise ValueError('mock/diagnostic source is not trainable')
        if record.get('split') != required_split:
            raise ValueError(f'record split must be {required_split}')
        snapshot, target = record.get('input'), record.get('target')
        version = snapshot.get('schema_version') if isinstance(snapshot, dict) else None
        schema = {'root-step/2.0': 'root-step-2.0', 'root-step/2.1': 'root-step-2.1'}.get(version)
        if not schema:
            raise ValueError('unsupported input contract')
        validate_schema(snapshot, schema)
        validate_schema(target, 'root-decision-2.0')
        for key in ('request_id', 'task_id', 'task_revision'):
            if snapshot[key] != target[key]:
                raise ValueError('target does not echo its snapshot')
        validated.append(record)
    if not validated:
        raise ValueError('training dataset is empty')
    return validated


def load_records(path) -> list[dict]:
    records = []
    with Path(path).open('r', encoding='utf-8-sig') as stream:
        for line in stream:
            if line.strip():
                records.append(json.loads(line))
    return records


def build_training_prompt(record: dict, system_policy: str) -> dict:
    return {
        'prompt': [
            {'role': 'system', 'content': system_policy},
            {'role': 'user', 'content': serialize_prompt(record['input'])},
        ],
        'completion': [{'role': 'assistant', 'content': serialize_canonical(record['target'])}],
    }


class DecisionDataset:
    def __init__(self, encoded: list[dict[str, Any]]):
        self.encoded = encoded

    def __len__(self):
        return len(self.encoded)

    def __getitem__(self, index):
        return self.encoded[index]


def collate_batch(batch, pad_token_id: int):
    import torch
    max_length = max(len(item['input_ids']) for item in batch)
    input_ids, attention, labels = [], [], []
    for item in batch:
        padding = max_length - len(item['input_ids'])
        input_ids.append(item['input_ids'] + [pad_token_id] * padding)
        attention.append(item['attention_mask'] + [0] * padding)
        labels.append(item['labels'] + [-100] * padding)
    return {
        'input_ids': torch.tensor(input_ids, dtype=torch.long),
        'attention_mask': torch.tensor(attention, dtype=torch.long),
        'labels': torch.tensor(labels, dtype=torch.long),
    }


def _load_model(config: ModelConfig, project_root: Path):
    import torch
    from transformers import AutoModelForCausalLM, BitsAndBytesConfig
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA required; no silent CPU fallback')
    quant = config.quantization
    dtype = torch.bfloat16 if quant['compute_dtype'] == 'bfloat16' else torch.float16
    model = AutoModelForCausalLM.from_pretrained(
        project_root / config.local_path,
        local_files_only=True,
        trust_remote_code=False,
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type=quant['quant_type'],
            bnb_4bit_use_double_quant=quant['double_quant'],
            bnb_4bit_compute_dtype=dtype,
        ),
        device_map={'': 0},
        torch_dtype=dtype,
        attn_implementation='sdpa',
    )
    return model


def load_training_artifact(dataset_path, manifest_path, *, required_split='train') -> tuple[list[dict], dict]:
    """Load only a dataset/manifest pair produced by the export gate."""
    manifest = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    if manifest.get('format') != ARTIFACT_FORMAT:
        raise ValueError('unsupported training artifact format')
    if manifest.get('dataset_sha256') != sha256_file(dataset_path):
        raise ValueError('training dataset hash does not match manifest')
    gate = manifest.get('gate') or {}
    required_gate = ('all_split_train', 'no_mock_source', 'oracle_verified', 'episode_terminal',
                     'independent_check', 'split_manifest_checked')
    if any(gate.get(key) is not True for key in required_gate if key != 'all_split_train'):
        raise ValueError('training artifact gate is incomplete')
    if required_split == 'train' and gate.get('all_split_train') is not True:
        raise ValueError('training artifact is not split=train')
    if manifest.get('split') != required_split:
        raise ValueError('training artifact split mismatch')
    if not manifest.get('model_version') or not manifest.get('registry_version') or not manifest.get('system_policy_sha256'):
        raise ValueError('training artifact lacks model/registry/policy binding')
    records = load_records(dataset_path)
    entries = manifest.get('records') or []
    if len(records) != manifest.get('record_count') or len(entries) != len(records):
        raise ValueError('training artifact record count mismatch')
    for record, entry in zip(records, entries):
        if entry.get('sample_id') != record.get('sample_id') or entry.get('split') != required_split:
            raise ValueError('training artifact record identity mismatch')
        if entry.get('record_sha256') != digest_record(record):
            raise ValueError('training artifact record hash mismatch')
    from contracts.split_integrity import bind_records, inventory_hash
    inventory = manifest.get('split_inventory')
    if not isinstance(inventory, list) or inventory_hash(inventory) != manifest.get('split_inventory_sha256'):
        raise ValueError('missing or tampered split inventory; re-export legacy artifact')
    bind_records(records, inventory)
    return records, manifest


def _hash_directory(path: Path) -> str:
    hasher = hashlib.sha256()
    for file in sorted(Path(path).rglob('*')):
        if file.is_file():
            hasher.update(str(file.relative_to(path)).replace('\\', '/').encode('utf-8'))
            hasher.update(b'\0')
            hasher.update(sha256_file(file).encode('ascii'))
    return hasher.hexdigest()


def train(*, config_path, dataset_path, manifest_path, output_dir, run_id, system_policy,
          dev_dataset=None, dev_manifest=None, project_root='.', max_steps=None, resume=None, dry_run=False):
    """Run QLoRA.  ``dry_run`` validates and tokenizes without loading weights."""
    root = Path(project_root)
    config = ModelConfig.load(config_path)
    base_artifact_sha = None
    if not dry_run:
        if not config.weights_sha256:
            raise ValueError('pinned weights_sha256 required before training')
        base_artifact_sha = _hash_directory(root / config.local_path)
        if base_artifact_sha != config.weights_sha256:
            raise ValueError('local base weights do not match pinned weights_sha256')
    records, artifact = load_training_artifact(dataset_path, manifest_path)
    policy_sha = hashlib.sha256(system_policy.encode('utf-8')).hexdigest()
    if artifact.get('system_policy_sha256') != policy_sha:
        raise ValueError('system policy does not match exported artifact')
    validated = validate_training_records(records, system_policy)
    dev_validated = []
    dev_artifact = None
    if dev_dataset is not None:
        if dev_manifest is None:
            raise ValueError('dev_manifest required when dev_dataset is set')
        dev_records, dev_artifact = load_training_artifact(dev_dataset, dev_manifest, required_split='dev')
        if dev_artifact.get('system_policy_sha256') != policy_sha:
            raise ValueError('dev artifact policy does not match')
        if (dev_artifact.get('model_version'), dev_artifact.get('registry_version')) != (
                artifact.get('model_version'), artifact.get('registry_version')):
            raise ValueError('dev/train artifact model-registry mismatch')
        dev_validated = validate_training_records(dev_records, system_policy, required_split='dev')
        from contracts.split_integrity import validate_inventory
        validate_inventory(records + dev_records)
    training = config.training
    max_length = int(training.get('sequence_length', 0))
    if max_length <= 0:
        raise ValueError('positive sequence_length required')
    micro_batch = int(training.get('micro_batch', 1))
    gradient_accumulation = int(training.get('gradient_accumulation', 1))
    learning_rate = float(training.get('learning_rate', 0))
    if micro_batch < 1 or gradient_accumulation < 1 or learning_rate <= 0:
        raise ValueError('invalid training proposal')
    from transformers import AutoTokenizer
    tokenizer_path = Path(config.local_path)
    if not tokenizer_path.is_absolute():
        tokenizer_path = root / tokenizer_path
    tokenizer = AutoTokenizer.from_pretrained(
        tokenizer_path,
        local_files_only=True,
        trust_remote_code=False,
    )
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    encoded = []
    for record in validated:
        encoded.append(encode_training_record(build_training_prompt(record, system_policy), tokenizer, max_length))
    dev_encoded = []
    for record in dev_validated:
        dev_encoded.append(encode_training_record(build_training_prompt(record, system_policy), tokenizer, max_length))
    dataset_sha = hashlib.sha256(Path(dataset_path).read_bytes()).hexdigest()
    memory_gate = 'not_run'
    manifest = {
        'run_id': run_id,
        'base_revision': config.revision,
        'base_path': config.local_path,
        'base_artifact_sha256': base_artifact_sha,
        'weights_hash_verified': base_artifact_sha is not None,
        'artifact_manifest_sha256': sha256_file(manifest_path),
        'model_version': f"{Path(config.local_path).name}@{config.revision}",
        'dataset_model_version': artifact['model_version'],
        'registry_version': artifact['registry_version'],
        'dataset_path': str(dataset_path),
        'dataset_sha256': dataset_sha,
        'records': len(validated),
        'dev_records': len(dev_validated),
        'dev_dataset_sha256': dev_artifact.get('dataset_sha256') if dev_artifact else None,
        'dev_artifact_manifest_sha256': sha256_file(dev_manifest) if dev_manifest else None,
        'system_policy_sha256': hashlib.sha256(system_policy.encode('utf-8')).hexdigest(),        'sequence_length': max_length,
        'micro_batch': micro_batch,
        'gradient_accumulation': gradient_accumulation,
        'learning_rate': learning_rate,
        'status': 'dry_run' if dry_run else 'trained',
        'retention': 'keep_all_checkpoints',
        'memory_gate': memory_gate,
    }
    if dry_run:
        return manifest

    output = Path(output_dir) / run_id
    if output.exists() and not resume:
        raise FileExistsError(f'run output exists: {output}')
    output.mkdir(parents=True, exist_ok=True)
    model = _load_model(config, root)
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import Trainer, TrainingArguments
    model = prepare_model_for_kbit_training(
        model,
        use_gradient_checkpointing=True,
        gradient_checkpointing_kwargs={'use_reentrant': bool(training.get('gradient_checkpointing_use_reentrant', False))},
    )
    lora_config = config.lora
    model = get_peft_model(model, LoraConfig(
        r=int(lora_config['r']),
        lora_alpha=int(lora_config['alpha']),
        lora_dropout=float(lora_config['dropout']),
        bias='none',
        task_type='CAUSAL_LM',
        target_modules=list(lora_config['targets']),
    ))
    model.config.use_cache = False
    model.enable_input_require_grads()
    memory_gate = 'not_run'
    if not dry_run and bool(training.get('memory_probe', True)):
        import torch
        model.train()
        device = next(model.parameters()).device
        probe_ids = torch.full((1, max_length), tokenizer.pad_token_id, dtype=torch.long, device=device)
        probe_mask = torch.ones_like(probe_ids)
        probe_loss = model(input_ids=probe_ids, attention_mask=probe_mask, labels=probe_ids).loss
        probe_loss.backward()
        model.zero_grad(set_to_none=True)
        torch.cuda.empty_cache()
        memory_gate = f'probed_{max_length}'
    training_kwargs = {
        'output_dir': str(output / 'checkpoints'),
        'per_device_train_batch_size': micro_batch,
        'gradient_accumulation_steps': gradient_accumulation,
        'learning_rate': learning_rate,
        'num_train_epochs': float(training.get('epochs', 2)),
        'max_steps': -1 if max_steps is None else int(max_steps),
        'bf16': True,
        'logging_steps': 1,
        'save_strategy': 'steps',
        'save_steps': max(1, int(training.get('save_steps', 50))),
        'save_total_limit': None,
        'report_to': [],
        'remove_unused_columns': False,
        'gradient_checkpointing': True,
        'gradient_checkpointing_kwargs': {'use_reentrant': bool(training.get('gradient_checkpointing_use_reentrant', False))},
        'optim': 'paged_adamw_8bit',
        'dataloader_pin_memory': False,
    }
    if dev_encoded:
        eval_every = max(1, int(training.get('eval_steps', training.get('save_steps', 50))))
        training_kwargs.update({
            'per_device_eval_batch_size': 1,
            'eval_strategy': 'steps',
            'eval_steps': eval_every,
            'save_steps': eval_every,
            'load_best_model_at_end': True,
            'metric_for_best_model': 'eval_loss',
            'greater_is_better': False,
        })
    arguments = TrainingArguments(**training_kwargs)
    callbacks = []
    loss_stop = training.get('early_stop_train_loss')
    if loss_stop is not None:
        loss_stop = float(loss_stop)
        if loss_stop <= 0:
            raise ValueError('early_stop_train_loss must be positive')
        from transformers import TrainerCallback

        class StopOnTrainLoss(TrainerCallback):
            def on_log(self, args, state, control, logs=None, **kwargs):
                if logs and logs.get('loss') is not None and logs['loss'] <= loss_stop:
                    control.should_training_stop = True

        callbacks.append(StopOnTrainLoss())
    trainer_cls = Trainer
    if bool(training.get('chunked_target_loss', False)):
        import torch.nn.functional as torch_functional

        class TargetLogitsTrainer(Trainer):
            def compute_loss(self, model, inputs, return_outputs=False, **kwargs):
                labels = inputs['labels']
                target_lengths = labels.ne(-100).sum(dim=-1)
                keep = int(target_lengths.max().item()) + 1
                keep = min(keep, labels.shape[1])
                shifted = torch_functional.pad(labels, (0, 1), value=-100)[..., 1:]
                shift_labels = shifted[..., -keep:].contiguous()
                outputs = model(**inputs, logits_to_keep=keep, shift_labels=shift_labels)
                loss = outputs.loss
                return (loss, outputs) if return_outputs else loss

        trainer_cls = TargetLogitsTrainer

    trainer = trainer_cls(
        model=model,
        args=arguments,
        train_dataset=DecisionDataset(encoded),
        eval_dataset=DecisionDataset(dev_encoded) if dev_encoded else None,
        data_collator=lambda batch: collate_batch(batch, tokenizer.pad_token_id),
        processing_class=tokenizer,
        callbacks=callbacks,
    )
    trainer.train(resume_from_checkpoint=resume)
    adapter_dir = output / 'adapter'
    model.save_pretrained(adapter_dir)
    tokenizer.save_pretrained(adapter_dir)
    import torch
    manifest['status'] = 'trained'
    manifest['memory_gate'] = memory_gate
    manifest['adapter_path'] = str(adapter_dir)
    if dev_encoded:
        manifest['dev_loss'] = float(trainer.state.best_metric) if trainer.state.best_metric is not None else None
        manifest['best_checkpoint'] = trainer.state.best_model_checkpoint
    manifest['peak_allocated_bytes'] = int(torch.cuda.max_memory_allocated())
    manifest['peak_reserved_bytes'] = int(torch.cuda.max_memory_reserved())
    manifest_path = Path(output_dir).parent / 'manifests' / f'{run_id}.json'
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return manifest


def train_format(*, config_path, corpus_path, corpus_manifest, output_dir, run_id, system_policy,
                 model_version='format-warmup', registry_version='format-corpus', project_root='.',
                 max_steps=None):
    """Format-only JSON warm-up. Never claims decision eligibility."""
    root = Path(project_root)
    config = ModelConfig.load(config_path)
    if not config.weights_sha256:
        raise ValueError('pinned weights_sha256 required before format warm-up')
    base_sha = _hash_directory(root / config.local_path)
    if base_sha != config.weights_sha256:
        raise ValueError('local base weights do not match pinned weights_sha256')
    corpus = load_records(corpus_path)
    if not corpus:
        raise ValueError('format corpus is empty')
    for record in corpus:
        if record.get('format_only') is not True or record.get('train_eligible') is not False:
            raise ValueError('format corpus must be format_only and not train_eligible')
        if record.get('branch_control') != 'deferred_to_distill':
            raise ValueError('format corpus must defer branch control')
        completion = record.get('completion') or []
        if len(completion) != 1 or completion[0].get('role') != 'assistant':
            raise ValueError('format completion must be one assistant message')
        target = json.loads(completion[0]['content'])
        validate_schema(target, 'root-decision-2.0')
        prompt = record.get('prompt') or []
        if [item.get('role') for item in prompt] != ['system', 'user']:
            raise ValueError('format prompt must be system+user')
        if not isinstance(system_policy, str) or len(system_policy.strip()) < SYSTEM_POLICY_MIN:
            raise ValueError('explicit system policy required')
    training = config.training
    max_length = int(training.get('sequence_length', 0))
    if max_length <= 0:
        raise ValueError('positive sequence_length required')
    from transformers import AutoTokenizer
    tokenizer_path = Path(config.local_path)
    if not tokenizer_path.is_absolute():
        tokenizer_path = root / tokenizer_path
    tokenizer = AutoTokenizer.from_pretrained(tokenizer_path, local_files_only=True, trust_remote_code=False)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    encoded = [encode_training_record(record, tokenizer, max_length) for record in corpus]
    output = Path(output_dir) / run_id
    if output.exists():
        raise FileExistsError(f'run output exists: {output}')
    output.mkdir(parents=True, exist_ok=True)
    import torch
    model = _load_model(config, root)
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import Trainer, TrainingArguments
    model = prepare_model_for_kbit_training(
        model, use_gradient_checkpointing=True,
        gradient_checkpointing_kwargs={'use_reentrant': bool(training.get('gradient_checkpointing_use_reentrant', False))})
    model = get_peft_model(model, LoraConfig(
        r=int(config.lora['r']), lora_alpha=int(config.lora['alpha']),
        lora_dropout=float(config.lora['dropout']), bias='none', task_type='CAUSAL_LM',
        target_modules=list(config.lora['targets'])))
    model.config.use_cache = False
    model.enable_input_require_grads()
    model.train()
    device = next(model.parameters()).device
    probe_ids = torch.full((1, max_length), tokenizer.pad_token_id, dtype=torch.long, device=device)
    loss = model(input_ids=probe_ids, attention_mask=torch.ones_like(probe_ids), labels=probe_ids).loss
    loss.backward()
    model.zero_grad(set_to_none=True)
    torch.cuda.empty_cache()
    arguments = TrainingArguments(
        output_dir=str(output / 'checkpoints'), per_device_train_batch_size=int(training.get('micro_batch', 1)),
        gradient_accumulation_steps=int(training.get('gradient_accumulation', 1)),
        learning_rate=float(training.get('learning_rate', 1e-4)), num_train_epochs=1.0,
        max_steps=-1 if max_steps is None else int(max_steps), bf16=True, logging_steps=1,
        save_strategy='steps', save_steps=100, save_total_limit=None, report_to=[],
        remove_unused_columns=False, gradient_checkpointing=True,
        gradient_checkpointing_kwargs={'use_reentrant': bool(training.get('gradient_checkpointing_use_reentrant', False))},
        optim='paged_adamw_8bit', dataloader_pin_memory=False)
    trainer = Trainer(model=model, args=arguments, train_dataset=DecisionDataset(encoded),
                      data_collator=lambda batch: collate_batch(batch, tokenizer.pad_token_id),
                      processing_class=tokenizer)
    trainer.train()
    adapter_dir = output / 'adapter'
    model.save_pretrained(adapter_dir)
    tokenizer.save_pretrained(adapter_dir)
    manifest = {
        'run_id': run_id, 'status': 'format_only_trained', 'format_only': True,
        'decision_eligible': False, 'train_eligible': False,
        'base_revision': config.revision, 'base_path': config.local_path,
        'base_artifact_sha256': base_sha, 'weights_hash_verified': True,
        'corpus_path': str(corpus_path), 'corpus_sha256': sha256_file(corpus_path),
        'corpus_manifest': str(corpus_manifest), 'records': len(corpus),
        'model_version': model_version, 'registry_version': registry_version,
        'system_policy_sha256': hashlib.sha256(system_policy.encode('utf-8')).hexdigest(),
        'sequence_length': max_length, 'max_steps': max_steps,
        'memory_gate': f'probed_{max_length}', 'retention': 'keep_all_checkpoints',
        'adapter_path': str(adapter_dir),
        'peak_allocated_bytes': int(torch.cuda.max_memory_allocated()),
        'peak_reserved_bytes': int(torch.cuda.max_memory_reserved()),
    }
    manifest_path = Path(output_dir).parent / 'manifests' / f'{run_id}.json'
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description='QLoRA training for root decision model')
    parser.add_argument('--config', required=True)
    parser.add_argument('--dataset')
    parser.add_argument('--manifest')
    parser.add_argument('--dev-dataset')
    parser.add_argument('--dev-manifest')
    parser.add_argument('--format-corpus')
    parser.add_argument('--format-manifest')
    parser.add_argument('--model-version', default='format-warmup')
    parser.add_argument('--registry-version', default='format-corpus')
    parser.add_argument('--output-dir', default='model/checkpoints')
    parser.add_argument('--project-root', default='.')
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--system-policy-file', required=True)
    parser.add_argument('--max-steps', type=int, default=None)
    parser.add_argument('--resume', default=None)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    policy = Path(args.system_policy_file).read_text(encoding='utf-8')
    if args.format_corpus:
        if not args.format_manifest:
            parser.error('--format-manifest required with --format-corpus')
        manifest = train_format(
            config_path=args.config,
            corpus_path=args.format_corpus,
            corpus_manifest=args.format_manifest,
            output_dir=args.output_dir,
            run_id=args.run_id,
            system_policy=policy,
            model_version=args.model_version,
            registry_version=args.registry_version,
            project_root=args.project_root,
            max_steps=args.max_steps,
        )
    else:
        if not args.dataset or not args.manifest:
            parser.error('--dataset and --manifest required for decision training')
        manifest = train(
            config_path=args.config,
            dataset_path=args.dataset,
            manifest_path=args.manifest,
            dev_dataset=args.dev_dataset,
            dev_manifest=args.dev_manifest,
            output_dir=args.output_dir,
            run_id=args.run_id,
            system_policy=policy,
            project_root=args.project_root,
            max_steps=args.max_steps,
            resume=args.resume,
            dry_run=args.dry_run,
        )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
