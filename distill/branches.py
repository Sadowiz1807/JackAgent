"""Training-only branch scheduler. No executor, model or production state mutation."""
from dataclasses import dataclass, field
import copy
import math
from .config import FEATURES


@dataclass
class Branch:
    branch_id: str
    snapshot_id: str
    snapshot: dict
    checkpoint: dict
    score: float
    tokens: int = 0
    decisions: int = 0
    horizon: int = 3
    status: str = 'ready'
    events: list = field(default_factory=list)


class BranchCoordinator:
    def __init__(self, weights):
        if set(weights) != set(FEATURES) or any(not math.isfinite(v) or v < 0 for v in weights.values()):
            raise ValueError('explicit nonnegative finite weights required')
        self.weights = dict(weights)
        self.branches = {}

    def score(self, vector):
        if set(vector) != set(FEATURES) or any(not math.isfinite(v) or not 0 <= v <= 1 for v in vector.values()):
            raise ValueError('task pack must provide normalized verified vector in [0,1]')
        return sum(self.weights[k] * vector[k] * (1 if k in FEATURES[:3] else -1) for k in FEATURES)

    def fork(self, scenario_id, snapshot, checkpoint, vector, *, origin='student'):
        if origin != 'student':
            raise ValueError('recursive teacher forks forbidden')
        key = (scenario_id, snapshot['snapshot_id'])
        if key in self.branches:
            return self.branches[key]
        branch = Branch(f'{scenario_id}:{snapshot["snapshot_id"]}:tm', snapshot['snapshot_id'],
                        copy.deepcopy(snapshot), copy.deepcopy(checkpoint), self.score(vector))
        self.branches[key] = branch
        return branch

    def next(self):
        candidates = [b for b in self.branches.values() if b.status == 'ready']
        return min(candidates, key=lambda b: (-b.score, b.tokens, b.branch_id)) if candidates else None

    def record_decision(self, branch, *, tokens, terminal=False, rejected=False):
        if branch.status != 'ready' or type(tokens) is not int or tokens < 0:
            raise ValueError('branch not ready or invalid usage')
        branch.decisions += 1
        branch.tokens += tokens
        if rejected:
            branch.status = 'safety_rejected'
        elif terminal:
            branch.status = 'terminal'
        elif branch.decisions >= branch.horizon:
            branch.status = 'awaiting_evaluation'

    def evaluate_horizon(self, branch, *, progress, feasible, evidence, vector):
        if branch.status != 'awaiting_evaluation':
            raise ValueError('not at horizon')
        branch.events.append({'decisions': branch.decisions, 'progress': progress,
                              'feasible': feasible, 'evidence': copy.deepcopy(evidence)})
        if branch.decisions >= 9:
            branch.status = 'horizon_exhausted'
        elif feasible is False:
            branch.status = 'proven_infeasible' if evidence else 'quarantine'
        elif progress is True and evidence:
            branch.score = self.score(vector)
            branch.horizon += 3
            branch.status = 'ready'
        else:
            branch.status = 'quarantine'
