"""Model artifact settings; defaults come from the reviewed project profile."""
from dataclasses import dataclass
from pathlib import Path
import json


@dataclass(frozen=True)
class ModelConfig:
    local_path: str
    revision: str
    enable_thinking: bool
    quantization: dict
    lora: dict

    @classmethod
    def load(cls, path):
        data=json.loads(Path(path).read_text(encoding='utf-8'))
        if data['enable_thinking'] is not False:
            raise ValueError('decision model must use non-thinking mode')
        if not data.get('revision') or not data.get('local_path'):
            raise ValueError('pinned local artifact required')
        return cls(data['local_path'],data['revision'],False,data['quantization'],data['lora'])
