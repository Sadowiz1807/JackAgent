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


def validate_training_records(records: Iterable[dict], system_policy: str) -> list[dict]:
    if not isinstance(system_policy, str) or len(system_policy.strip()) < SYSTEM_POLICY_MIN:
        raise ValueError('explicit system policy required')
    validated = []
    for record in records:
        if record.get('dataset_version') != 'root-sft/2.0':
            raise ValueError('unsupported dataset version')
        review = record.get('review') or {}
        if review.get('status') != 'ACCEPTED' or not review.get('reviewer') or not review.get('reviewed_at'):
            raise ValueError('explicit human ACCEPTED review required')
        provenance = record.get('provenance') or {}
        if provenance.get('train_eligible') is not True:
            raise ValueError('record is not train_eligible=true')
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


def train(*, config_path, dataset_path, output_dir, run_id, system_policy, project_root='.', max_steps=None, resume=None, dry_run=False):
    """Run QLoRA.  ``dry_run`` validates and tokenizes without loading weights."""
    root = Path(project_root)
    config = ModelConfig.load(config_path)
    records = load_records(dataset_path)
    validated = validate_training_records(records, system_policy)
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
    dataset_sha = hashlib.sha256(Path(dataset_path).read_bytes()).hexdigest()
    manifest = {
        'run_id': run_id,
        'base_revision': config.revision,
        'base_path': config.local_path,
        'dataset_path': str(dataset_path),
        'dataset_sha256': dataset_sha,
        'records': len(validated),
        'system_policy_sha256': hashlib.sha256(system_policy.encode('utf-8')).hexdigest(),
        'sequence_length': max_length,
        'micro_batch': micro_batch,
        'gradient_accumulation': gradient_accumulation,
        'learning_rate': learning_rate,
        'status': 'dry_run' if dry_run else 'trained',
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
    arguments = TrainingArguments(
        output_dir=str(output / 'checkpoints'),
        per_device_train_batch_size=micro_batch,
        gradient_accumulation_steps=gradient_accumulation,
        learning_rate=learning_rate,
        num_train_epochs=float(training.get('epochs', 2)),
        max_steps=-1 if max_steps is None else int(max_steps),
        bf16=True,
        logging_steps=1,
        save_strategy='steps',
        save_steps=max(1, int(training.get('save_steps', 50))),
        save_total_limit=1,
        report_to=[],
        remove_unused_columns=False,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={'use_reentrant': bool(training.get('gradient_checkpointing_use_reentrant', False))},
        optim='paged_adamw_8bit',
        dataloader_pin_memory=False,
    )
    trainer = Trainer(
        model=model,
        args=arguments,
        train_dataset=DecisionDataset(encoded),
        data_collator=lambda batch: collate_batch(batch, tokenizer.pad_token_id),
        processing_class=tokenizer,
    )
    trainer.train(resume_from_checkpoint=resume)
    adapter_dir = output / 'adapter'
    model.save_pretrained(adapter_dir)
    tokenizer.save_pretrained(adapter_dir)
    import torch
    manifest['status'] = 'trained'
    manifest['adapter_path'] = str(adapter_dir)
    manifest['peak_allocated_bytes'] = int(torch.cuda.max_memory_allocated())
    manifest['peak_reserved_bytes'] = int(torch.cuda.max_memory_reserved())
    manifest_path = Path(output_dir).parent / 'manifests' / f'{run_id}.json'
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description='QLoRA training for root decision model')
    parser.add_argument('--config', required=True)
    parser.add_argument('--dataset', required=True)
    parser.add_argument('--output-dir', default='model/checkpoints')
    parser.add_argument('--project-root', default='.')
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--system-policy-file', required=True)
    parser.add_argument('--max-steps', type=int, default=None)
    parser.add_argument('--resume', default=None)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    policy = Path(args.system_policy_file).read_text(encoding='utf-8')
    manifest = train(
        config_path=args.config,
        dataset_path=args.dataset,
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
