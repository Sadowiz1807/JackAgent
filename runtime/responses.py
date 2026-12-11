"""Acknowledgment, notifications and TTS queues (HARNESS.md §13.3).

Questions always win over notifications; notifications are coalesced inside a
short window but must still name every finished task (AR1–AR5).  Text is kept
when delivery fails so it can be replayed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Mapping

from runtime.clock import Clock, parse_iso
from runtime.errors import error
from runtime.store import next_id
from runtime.tasks import TaskStore

__all__ = ["ResponseService", "TTSQueue", "TTSItem"]


@dataclass
class TTSItem:
    kind: str
    text: str
    task_id: str | None = None
    question_id: str | None = None
    notification_id: str | None = None
    label: str | None = None


class TTSQueue:
    def __init__(self, *, coalesce_window_s: float = 5.0) -> None:
        self.coalesce_window_s = coalesce_window_s
        self.question_queue: list[TTSItem] = []
        self.notification_queue: list[TTSItem] = []
        self.presented_question: str | None = None
        self.recording = False
        self._last_notification_at: float | None = None

    def enqueue_question(self, item: TTSItem) -> None:
        if item.kind != "question" or (not item.task_id and not str(item.question_id).startswith("rq_")):
            raise error("schema_invalid", "question TTS must be bound to a task or routing segment")
        self.question_queue.append(item)

    def enqueue_notification(self, item: TTSItem, *, now: float) -> None:
        if item.kind != "notification":
            raise error("schema_invalid", "notification TTS item expected")
        if self._last_notification_at is not None and now - self._last_notification_at <= self.coalesce_window_s:
            if self.notification_queue:
                merged = self.notification_queue[-1]
                merged.text = f"{merged.text} {item.text}".strip()
                return
        self.notification_queue.append(item)
        self._last_notification_at = now

    def next(self) -> TTSItem | None:
        if self.question_queue:
            item = self.question_queue.pop(0)
            self.presented_question = item.question_id
            return item
        if self.recording or self.presented_question is not None:
            return None
        if self.notification_queue:
            return self.notification_queue.pop(0)
        return None

    def question_answered(self, question_id: str) -> None:
        if self.presented_question == question_id:
            self.presented_question = None


class ResponseService:
    def __init__(self, store: TaskStore, clock: Clock) -> None:
        self.store = store
        self.clock = clock

    # ------------------------------------------------------------------
    @staticmethod
    def acknowledgment(decision_type: str, task_label: str) -> str:
        # Template text only; never claims success (AR5).
        templates = {
            "call_tools": "Đang thực hiện {label}.",
            "ask_user": "Cần thêm thông tin cho {label}.",
            "report_blocked": "Chưa thể tiếp tục {label}.",
            "finish": "Đang kiểm tra kết quả {label}.",
        }
        return templates.get(decision_type, "Đã nhận yêu cầu cho {label}.").format(label=task_label)

    # ------------------------------------------------------------------
    def queue_notification(
        self,
        task: Mapping[str, Any],
        *,
        outcome: str,
        message: str,
        payload: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.store.db.transaction() as conn:
            notification_id = next_id(conn, "notification", prefix="notif_", width=4)
        self.store.commit(
            task["task_id"],
            "notification_queued",
            {
                "notification_id": notification_id,
                "label": task["label"],
                "outcome": outcome,
                "message": message,
                "payload": dict(payload or {}),
            },
        )
        return self.get(notification_id)

    def get(self, notification_id: str) -> dict[str, Any]:
        row = self.store.db.conn.execute(
            "SELECT * FROM notifications WHERE notification_id = ?", (notification_id,)
        ).fetchone()
        if row is None:
            raise error("schema_invalid", f"unknown notification {notification_id}")
        notification = dict(row)
        notification["delivered"] = bool(notification["delivered"])
        notification["payload"] = json.loads(notification["payload"])
        return notification

    def deliver(self, notification_id: str, *, delivered: bool = True) -> bool:
        notification = self.get(notification_id)
        if notification["delivered"]:
            return False
        if delivered:
            self.store.commit(None, "notification_delivered", {"notification_id": notification_id})
        return True

    def pending(self) -> list[dict[str, Any]]:
        rows = self.store.db.conn.execute(
            "SELECT notification_id FROM notifications WHERE delivered = 0 ORDER BY created_at"
        ).fetchall()
        return [self.get(row["notification_id"]) for row in rows]

    def coalesce(self, notifications: list[Mapping[str, Any]]) -> str:
        """AR4: merge delivery but keep every task label/outcome."""

        return " ".join(f"{item['label']}: {item['message']}" for item in notifications)
