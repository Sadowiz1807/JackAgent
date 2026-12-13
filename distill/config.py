"""Explicit configuration: no implicit endpoint, weights or monetary budget."""
from dataclasses import dataclass, field
from decimal import Decimal
import math
from .sandbox import SandboxPolicy

FEATURES = ('goal_progress', 'information_gain', 'evidence_gain', 'unrelated_actions', 'repetition', 'cost')


@dataclass(frozen=True)
class RunConfig:
    run_id: str
    mock: bool = True
    teacher_transport: str = 'workspace'
    teacher_workspace: str | None = None
    endpoint: str | None = None
    teacher_model: str | None = None
    api_key_env: str | None = None
    token_cap_per_scenario: int | None = None
    cost_cap: str | None = None
    score_weights: dict[str, float] = field(default_factory=dict)
    score_policy_version: str | None = None
    approved: bool = False
    calls_per_scenario: int = 120
    horizon: int = 3
    max_decisions: int = 9
    sandbox_mode: str = 'sandbox_read_only'
    sandbox_roots: tuple = ('data/datasets',)

    def validate(self):
        if not self.run_id:
            raise ValueError('run_id required')
        SandboxPolicy(mode=self.sandbox_mode, allowed_roots=self.sandbox_roots).validate()
        if (self.calls_per_scenario, self.horizon, self.max_decisions) != (120, 3, 9):
            raise ValueError('policy must match approved 120 calls / 3 horizon / 9 max')
        if self.token_cap_per_scenario is not None and (type(self.token_cap_per_scenario) is not int or self.token_cap_per_scenario <= 0):
            raise ValueError('positive integer token cap required')
        if self.cost_cap is not None:
            value = Decimal(self.cost_cap)
            if not value.is_finite() or value <= 0:
                raise ValueError('positive finite cost cap required')
        if self.score_weights:
            if set(self.score_weights) != set(FEATURES):
                raise ValueError('all score weights must be explicit')
            if any(not math.isfinite(v) or v < 0 for v in self.score_weights.values()):
                raise ValueError('weights must be finite and nonnegative')
        if self.teacher_transport != 'workspace':
            raise ValueError('only DeepSeek Harness workspace transport is enabled')
        if self.endpoint or self.api_key_env:
            raise ValueError('workspace transport does not use API endpoint or key')
        if not self.mock:
            if not self.teacher_workspace or not self.approved or not self.score_weights or not self.score_policy_version:
                raise ValueError('real collection requires approved workspace and score policy')
            raise ValueError('real rollout locked by user: DeepSeek per-request usage accounting unresolved')
        return self
