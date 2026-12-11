"""Turn intake, segmentation and routing (HARNESS.md §6).

The router never executes anything and never guesses a target: a reply,
update or cancel without an explicit target becomes ``clarify_route`` and a
routing question.  Segmentation keeps the raw turn immutable and resolves
quotes to Unicode code-point spans.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Sequence

from contracts.schema import validate_schema
from contracts.text import find_unique_span, normalize_text
from runtime.errors import error
from runtime.store import next_id
from runtime.tasks import TaskStore

__all__ = ["Router", "infer_explicit_target"]

_TASK_REF = re.compile(r"(?:tác vụ|tac vu|task)\s+([0-9]+)", re.IGNORECASE)


def infer_explicit_target(text: str, tasks: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """Resolve a spoken "Tác vụ 12" reference to an existing task.

    Only an explicit surface form is accepted; the nearest task is never used
    (RT3).  The Harness owns the span, the caller never supplies offsets.
    """

    match = _TASK_REF.search(text)
    if not match:
        return None
    task_id = f"task_{int(match.group(1))}"
    # An explicit surface pointing at a missing task is still an explicit
    # reference: the router will clarify `unknown_task`, never guess another.
    return {
        "source": "voice",
        "task_id": task_id,
        "surface": match.group(0),
        "span": {"start": match.start(), "end": match.end()},
    }


class Router:
    def __init__(self, store: TaskStore) -> None:
        self.store = store

    # -- intake --------------------------------------------------------
    def create_turn(
        self,
        text_raw: str,
        *,
        explicit_target: dict[str, Any] | None = None,
        asr: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not text_raw.strip():
            raise error("turn_empty", "empty turn")
        with self.store.db.transaction() as conn:
            turn_id = next_id(conn, "turn", prefix="turn_", width=4)
            conn.execute(
                "INSERT INTO turns(turn_id, text_raw, text_normalized, explicit_target, asr, created_at) VALUES(?, ?, ?, ?, ?, ?)",
                (
                    turn_id,
                    text_raw,
                    normalize_text(text_raw),
                    json.dumps(explicit_target, ensure_ascii=False) if explicit_target else None,
                    json.dumps(asr, ensure_ascii=False) if asr else None,
                    self.store.clock.now_iso(),
                ),
            )
        self.store.commit(
            None,
            "turn_received",
            {"text_raw": text_raw, "text_normalized": normalize_text(text_raw)},
            turn_id=turn_id,
            task_affecting=False,
        )
        return self.get_turn(turn_id)

    def get_turn(self, turn_id: str) -> dict[str, Any]:
        row = self.store.db.conn.execute("SELECT * FROM turns WHERE turn_id = ?", (turn_id,)).fetchone()
        if row is None:
            raise error("schema_invalid", f"unknown turn {turn_id}")
        turn = dict(row)
        for key in ("explicit_target", "asr"):
            turn[key] = json.loads(turn[key]) if turn[key] else None
        return turn

    def build_segments(
        self,
        turn: dict[str, Any],
        *,
        requested: Sequence[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Build ``turn-segments/1.0``.  ``requested`` items are ``{quote,
        explicit_target?}``; spans are resolved here, never by the model."""

        turn_id = turn["turn_id"]
        text = turn["text_raw"]
        segments: list[dict[str, Any]] = []
        if requested:
            for index, item in enumerate(requested, start=1):
                quote = item.get("quote") or ""
                span = find_unique_span(text, quote)
                if span is None:
                    raise error("grounding_invalid", "segment quote is missing or ambiguous")
                segments.append(
                    {
                        "segment_id": f"{turn_id}:seg_{index:02d}",
                        "source": {"ref": turn_id, "quote": quote, "span": {"start": span[0], "end": span[1]}},
                        "explicit_target": item.get("explicit_target"),
                    }
                )
        else:
            segments.append(
                {
                    "segment_id": f"{turn_id}:seg_01",
                    "source": {"ref": turn_id, "quote": text, "span": {"start": 0, "end": len(text)}},
                    "explicit_target": turn.get("explicit_target"),
                }
            )
        record = {"schema_version": "turn-segments/1.0", "turn_id": turn_id, "segments": segments}
        validate_schema(record, "turn-segments-1.0")
        with self.store.db.transaction() as conn:
            conn.execute("DELETE FROM segments WHERE turn_id = ?", (turn_id,))
            for order, segment in enumerate(segments, start=1):
                conn.execute(
                    "INSERT INTO segments(segment_id, turn_id, ord, source, explicit_target) VALUES(?, ?, ?, ?, ?)",
                    (
                        segment["segment_id"],
                        turn_id,
                        order,
                        json.dumps(segment["source"], ensure_ascii=False),
                        json.dumps(segment["explicit_target"], ensure_ascii=False) if segment["explicit_target"] else None,
                    ),
                )
        return record

    # -- routing -------------------------------------------------------
    def decide(
        self,
        turn: dict[str, Any],
        segment: dict[str, Any],
        decision: dict[str, Any],
        *,
        tasks: Sequence[dict[str, Any]],
    ) -> dict[str, Any]:
        """Validate a ``router/2.0`` decision, downgrading to ``clarify_route``
        when RT2–RT4 are not satisfied (a routing question, never a guess)."""

        candidate = dict(decision)
        candidate.setdefault("schema_version", "router/2.0")
        candidate.setdefault("turn_id", turn["turn_id"])
        candidate.setdefault("segment_id", segment["segment_id"])
        candidate.setdefault("target_question_id", None)
        candidate.setdefault("candidate_task_ids", [])
        candidate.setdefault("unresolved_reason", None)
        validate_schema(candidate, "router-2.0")

        tasks_by_id = {task["task_id"]: task for task in tasks}
        route_type = candidate["route_type"]
        target_id = candidate["target_task_id"]
        explicit = candidate["explicit_target"]

        if route_type == "new_task":
            if target_id is not None or explicit is not None:
                return self._clarify(candidate, "conflicting_target", list(tasks_by_id))
            return candidate

        if route_type == "clarify_route":
            candidate["target_task_id"] = None
            candidate["explicit_target"] = None
            candidate["candidate_task_ids"] = [
                task_id for task_id in candidate["candidate_task_ids"] if task_id in tasks_by_id
            ]
            if candidate["unresolved_reason"] is None:
                candidate["unresolved_reason"] = "missing_target"
            return candidate

        if target_id is None or explicit is None:
            return self._clarify(candidate, "missing_target", list(tasks_by_id))
        if explicit.get("task_id") != target_id:
            return self._clarify(candidate, "conflicting_target", list(tasks_by_id))
        if target_id not in tasks_by_id:
            return self._clarify(candidate, "unknown_task", list(tasks_by_id))

        if route_type == "reply":
            open_questions = self.store.open_questions(target_id)
            question_id = candidate["target_question_id"]
            if question_id is None and len(open_questions) > 1:
                return self._clarify(candidate, "ambiguous_question", [target_id])
            if question_id is not None:
                if not any(q["question_id"] == question_id for q in open_questions):
                    return self._clarify(candidate, "ambiguous_question", [target_id])
                if candidate["explicit_target"].get("question_id") not in (None, question_id):
                    return self._clarify(candidate, "conflicting_target", [target_id])
        if route_type == "cancel" and tasks_by_id[target_id]["status"] in {"COMPLETED", "FAILED", "CANCELLED"}:
            return self._clarify(candidate, "unknown_task", [target_id])
        return candidate

    def _clarify(self, decision: dict[str, Any], reason: str, candidates: list[str]) -> dict[str, Any]:
        clarified = dict(decision)
        clarified["route_type"] = "clarify_route"
        clarified["target_task_id"] = None
        clarified["target_question_id"] = None
        clarified["explicit_target"] = None
        clarified["candidate_task_ids"] = candidates
        clarified["unresolved_reason"] = reason
        return clarified

    def commit_route(self, turn_id: str, decision: dict[str, Any], *, task_id: str | None) -> dict[str, Any]:
        with self.store.db.transaction() as conn:
            conn.execute("UPDATE turns SET routed = 1 WHERE turn_id = ?", (turn_id,))
        return self.store.commit(
            task_id,
            "route_decided",
            decision,
            turn_id=turn_id,
            task_affecting=task_id is not None,
        )
