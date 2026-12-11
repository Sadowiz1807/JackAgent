"""JackAgent Harness runtime.

Deterministic core around the root decision model.  See ``docs/HARNESS.md`` for
the contracts; this package implements them without importing model training
code (ARCHITECTURE §16.4).
"""

from runtime.harness import Harness
from runtime.registry import Registry
from runtime.store import Database
from runtime.tasks import TaskStore

__all__ = ["Harness", "Registry", "Database", "TaskStore"]
