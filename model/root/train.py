"""Target-only token preparation. Full QLoRA execution remains gated/unimplemented."""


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


def train(*args, **kwargs):
    raise NotImplementedError('Full training requires accepted dataset, oracle eligibility, memory probe and resume/export implementation')
