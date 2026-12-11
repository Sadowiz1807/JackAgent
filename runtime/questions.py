"""Question lifecycle (HARNESS.md §7).

Business and confirmation questions belong to a task; routing questions belong
to a turn segment and never occupy the business slot.  Questions have no TTL
and are never auto-answered.
"""

from __future__ import annotations

from typing import Any

from runtime.errors import HarnessError, error
from runtime.tasks import TaskStore

__all__ = ["QuestionService"]


class QuestionService:
    def __init__(self, store: TaskStore) -> None:
        self.store = store

    def _assert_slot(self, task_id: str, kind: str) -> None:
        open_questions = self.store.open_questions(task_id)
        if kind == "business" and any(q["kind"] == "business" for q in open_questions):
            raise error("schema_invalid", f"task {task_id} already has an open business question")
        if kind == "confirmation" and any(q["kind"] == "confirmation" for q in open_questions):
            raise error("schema_invalid", f"task {task_id} already has an open confirmation question")

    def ask(
        self,
        *,
        task_id: str,
        kind: str,
        purpose: str,
        text: str,
        missing_fields: list[str] | None = None,
        argument_context: dict[str, str] | None = None,
        choices: list[dict[str, str]] | None = None,
        allow_free_text: bool = True,
        proposal_id: str | None = None,
        turn_id: str | None = None,
        segment_id: str | None = None,
        status: str = "presented",
    ) -> dict[str, Any]:
        task = self.store.require_task(task_id)
        if kind not in {"business", "confirmation"}:
            raise error("schema_invalid", f"invalid task question kind {kind}")
        self._assert_slot(task_id, kind)
        missing = list(missing_fields or [])
        if task["label"] not in text:
            text = f"{task['label']}: {text}"
        if kind == "confirmation":
            if not proposal_id:
                raise error("schema_invalid", "confirmation question requires proposal_id")
            if missing or argument_context is not None:
                raise error("schema_invalid", "confirmation question cannot carry argument_context/missing_fields")
        elif proposal_id is not None:
            raise error("schema_invalid", "proposal_id is only allowed for confirmation")
        if missing and argument_context is None:
            raise error("schema_invalid", "missing_fields requires argument_context")
        if not missing and argument_context is not None:
            raise error("schema_invalid", "argument_context requires missing_fields")

        with self.store.db.transaction() as conn:
            question_id = self.store.new_question_id(conn, task_id)
        question = {
            "question_id": question_id,
            "kind": kind,
            "task_id": task_id,
            "turn_id": turn_id,
            "segment_id": segment_id,
            "version": 1,
            "status": status,
            "purpose": purpose,
            "text": text,
            "missing_fields": missing,
            "argument_context": argument_context,
            "choices": list(choices or []),
            "allow_free_text": bool(allow_free_text),
            "proposal_id": proposal_id,
            "candidate_task_ids": [],
            "created_revision": task["revision"],
            "answered_by_turn_id": None,
        }
        from contracts.schema import validate_schema

        validate_schema(question, "question-2.0")
        from runtime.tasks import EventSpec

        self.store.commit_batch(
            task_id,
            [
                EventSpec("question_asked", question, turn_id),
                EventSpec("task_status_changed", {"status": "WAITING_USER", "reason": f"{kind}_question"}, turn_id),
            ],
        )
        return self.store.get_question(question_id)  # type: ignore[return-value]

    def ask_routing(
        self,
        *,
        turn_id: str,
        segment_id: str,
        text: str,
        choices: list[dict[str, str]] | None = None,
        candidate_task_ids: list[str] | None = None,
        allow_free_text: bool = True,
    ) -> dict[str, Any]:
        existing = [
            q
            for q in self.store.open_questions()
            if q["kind"] == "routing" and q["segment_id"] == segment_id and q["turn_id"] == turn_id
        ]
        if existing:
            raise error("schema_invalid", f"segment {segment_id} already has an open routing question")
        with self.store.db.transaction() as conn:
            question_id = self.store.new_routing_question_id(conn)
        question = {
            "question_id": question_id,
            "kind": "routing",
            "task_id": None,
            "turn_id": turn_id,
            "segment_id": segment_id,
            "version": 1,
            "status": "presented",
            "purpose": "clarification",
            "text": text,
            "missing_fields": [],
            "argument_context": None,
            "choices": list(choices or []),
            "allow_free_text": allow_free_text,
            "proposal_id": None,
            "candidate_task_ids": list(candidate_task_ids or []),
            "created_revision": None,
            "answered_by_turn_id": None,
        }
        from contracts.schema import validate_schema

        validate_schema(question, "question-2.0")
        self.store.commit(None, "routing_question_asked", question, turn_id=turn_id, task_affecting=False)
        return self.store.get_question(question_id)  # type: ignore[return-value]

    def answer(self, question_id: str, version: int, *, turn_id: str | None) -> dict[str, Any]:
        question = self.store.get_question(question_id)
        if question is None:
            raise error("schema_invalid", f"unknown question {question_id}")
        if question["status"] not in {"queued", "presented"}:
            raise error("schema_invalid", f"question {question_id} is {question['status']}")
        if int(version) != int(question["version"]):
            # Q5: stale answer is not applied; the old question is superseded.
            self.store.commit(
                question["task_id"],
                "question_superseded",
                {"question_id": question_id, "version": question["version"]},
                turn_id=turn_id,
            )
            raise error("stale_context", f"question {question_id} version {version} is stale")
        if question["kind"] == "routing":
            self.store.commit(
                None,
                "question_answered",
                {
                    "question_id": question_id,
                    "version": question["version"],
                    "answered_by_turn_id": turn_id,
                },
                turn_id=turn_id,
                task_affecting=False,
            )
            return self.store.get_question(question_id)  # type: ignore[return-value]
        self.store.commit(
            question["task_id"],
            "question_answered",
            {
                "question_id": question_id,
                "version": question["version"],
                "answered_by_turn_id": turn_id,
            },
            turn_id=turn_id,
            task_affecting=True,
        )
        return self.store.get_question(question_id)  # type: ignore[return-value]

    def cancel(self, question_id: str, *, reason: str = "cancelled") -> None:
        question = self.store.get_question(question_id)
        if question is None:
            raise error("schema_invalid", f"unknown question {question_id}")
        self.store.commit(
            question["task_id"],
            "question_cancelled",
            {"question_id": question_id, "version": question["version"], "reason": reason},
        )
