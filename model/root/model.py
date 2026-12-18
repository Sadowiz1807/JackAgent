"""Local Nemotron inference only; no executor, network, task store or training loop."""
import json
from pathlib import Path


class LocalPredictor:
    def __init__(self, config, project_root, *, system_policy, context_limit, max_new_tokens, adapter_path=None):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA required; no silent CPU fallback')
        if not 0 < max_new_tokens < context_limit:
            raise ValueError('invalid token budget')
        path=Path(project_root)/config.local_path
        self.tokenizer=AutoTokenizer.from_pretrained(path,local_files_only=True,trust_remote_code=False)
        quant=config.quantization
        dtype=torch.bfloat16 if quant['compute_dtype']=='bfloat16' else torch.float16
        self.model=AutoModelForCausalLM.from_pretrained(path,local_files_only=True,trust_remote_code=False,
            quantization_config=BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type=quant['quant_type'],
                bnb_4bit_use_double_quant=quant['double_quant'],bnb_4bit_compute_dtype=dtype),
            device_map={'':0},torch_dtype=dtype,attn_implementation='sdpa')
        if adapter_path is not None:
            from peft import PeftModel
            self.model = PeftModel.from_pretrained(self.model, adapter_path)
        self.model.eval()
        self.system_policy=system_policy
        self.context_limit=context_limit
        self.max_new_tokens=max_new_tokens

    def render(self, prompt):
        return self.tokenizer.apply_chat_template([{'role':'system','content':self.system_policy},
            {'role':'user','content':prompt}],tokenize=False,add_generation_prompt=True,enable_thinking=False)

    def count_tokens(self,prompt):
        return len(self.tokenizer(self.render(prompt),add_special_tokens=False)['input_ids'])

    def predict(self,prompt):
        import torch
        inputs=self.tokenizer(self.render(prompt),return_tensors='pt',add_special_tokens=False).to(self.model.device)
        if inputs['input_ids'].shape[1]+self.max_new_tokens>self.context_limit:
            raise ValueError('context_overflow; refusing truncation')
        with torch.inference_mode():
            output=self.model.generate(**inputs,max_new_tokens=self.max_new_tokens,do_sample=False,
                                       pad_token_id=self.tokenizer.eos_token_id)
        raw=self.tokenizer.decode(output[0,inputs['input_ids'].shape[1]:],skip_special_tokens=True)
        # Never strip markdown or reasoning to manufacture a passing decision.
        return json.loads(raw)
