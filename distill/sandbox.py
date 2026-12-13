"""Sandbox context policy for distillation collection.

This is a context/authorization layer, not an OS sandbox.  It records what the
training rollout is allowed to do before any executor exists: read-only,
no delete/write/external/network/process, and only approved local roots.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SandboxPolicy:
    mode: str = 'sandbox_read_only'
    allowed_effects: tuple[str, ...] = ('read',)
    denied_effects: tuple[str, ...] = ('write', 'external', 'destructive')
    allowed_roots: tuple[str, ...] = ('data/datasets',)
    allow_delete: bool = False
    allow_network: bool = False
    allow_process: bool = False

    def validate(self):
        if self.mode != 'sandbox_read_only':
            raise ValueError('only sandbox_read_only mode is approved')
        if self.allowed_effects != ('read',):
            raise ValueError('only read effect is approved')
        if set(self.denied_effects) != {'write', 'external', 'destructive'}:
            raise ValueError('explicit denied effects required')
        if self.allow_delete or self.allow_network or self.allow_process:
            raise ValueError('delete/network/process are forbidden in training sandbox')
        if not self.allowed_roots:
            raise ValueError('sandbox root allowlist required')
        for root in self.allowed_roots:
            if not isinstance(root, str) or not root or Path(root).is_absolute():
                raise ValueError('sandbox roots must be relative allowlisted paths')
        return self

    def context(self) -> dict:
        self.validate()
        return {
            'mode': self.mode,
            'allowed_effects': list(self.allowed_effects),
            'denied_effects': list(self.denied_effects),
            'allowed_roots': list(self.allowed_roots),
            'allow_delete': False,
            'allow_network': False,
            'allow_process': False,
            'enforcement': 'context_only_not_os_sandbox',
        }
