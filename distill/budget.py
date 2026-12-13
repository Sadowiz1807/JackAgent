"""Reserve before request; unknown usage keeps reservation. In-memory pilot ledger."""
from dataclasses import dataclass
from decimal import Decimal
from threading import RLock


@dataclass
class Reservation:
    scenario_id: str
    role: str
    tokens: int
    cost: Decimal
    settled: bool = False


class BudgetLedger:
    def __init__(self, token_cap: int, cost_cap: str, call_cap: int = 120):
        if type(token_cap) is not int or token_cap <= 0 or call_cap != 120:
            raise ValueError('explicit token cap and approved call cap required')
        self.token_cap, self.cost_cap, self.call_cap = token_cap, Decimal(cost_cap), call_cap
        if not self.cost_cap.is_finite() or self.cost_cap <= 0:
            raise ValueError('invalid cost cap')
        self.reservations = {}
        self.lock = RLock()

    def reserve(self, request_id, scenario_id, role, max_tokens, max_cost):
        cost = Decimal(max_cost)
        if role not in {'agent', 'user', 'label', 'scenario_author'}:
            raise ValueError('unknown teacher role')
        if type(max_tokens) is not int or max_tokens <= 0 or not cost.is_finite() or cost < 0:
            raise ValueError('invalid request upper bound')
        with self.lock:
            if request_id in self.reservations:
                raise ValueError('request ID already reserved; retries need unique IDs')
            same = [r for r in self.reservations.values() if r.scenario_id == scenario_id]
            calls = sum(r.role != 'scenario_author' for r in same)
            if role != 'scenario_author' and calls >= self.call_cap:
                raise ValueError('call budget exhausted')
            if sum(r.tokens for r in same) + max_tokens > self.token_cap:
                raise ValueError('token budget exhausted')
            if sum((r.cost for r in self.reservations.values()), Decimal(0)) + cost > self.cost_cap:
                raise ValueError('cost budget exhausted')
            self.reservations[request_id] = Reservation(scenario_id, role, max_tokens, cost)

    def settle(self, request_id, actual_tokens, actual_cost):
        cost = Decimal(actual_cost)
        with self.lock:
            record = self.reservations[request_id]
            if record.settled:
                raise ValueError('already settled')
            if type(actual_tokens) is not int or actual_tokens < 0 or not cost.is_finite() or cost < 0:
                raise ValueError('invalid usage')
            if actual_tokens > record.tokens or cost > record.cost:
                raise ValueError('provider exceeded reserved bound; stop run and reconcile')
            record.tokens, record.cost, record.settled = actual_tokens, cost, True

    # No release on timeout: absent settlement retains the conservative bound.
