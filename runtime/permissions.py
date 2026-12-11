"""Permission gate and one-shot confirmation tokens (HARNESS.md §11).

A confirmation is never a grant of permission: it only lets one already
validated proposal pass the same gate.  Tokens are HMAC-SHA256 bound to the
task revision, question version, registry version and arguments hash.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
from typing import Any, Mapping

from contracts.serialize import arguments_hash, serialize_canonical
from runtime.clock import Clock, parse_iso
from runtime.errors import error
from runtime.store import Database, next_id

__all__ = ["PermissionGate"]


class PermissionGate:
    def __init__(
        self,
        db: Database,
        clock: Clock,
        *,
        secret: bytes | None = None,
        ttl_s: int = 600,
    ) -> None:
        self.db = db
        self.clock = clock
        self.ttl_s = ttl_s
        self.secret = secret or secrets.token_bytes(32)

    # ------------------------------------------------------------------
    def policy_for(self, capability: Mapping[str, Any], policy: Mapping[str, Any]) -> str:
        effect = capability["execution"]["effect"]
        if effect == "read":
            return "auto"
        if effect == "write":
            if capability["execution"]["verification"] == "none":
                raise error("permission_denied", "write capability without verification cannot be registered")
            return "auto"
        if effect in policy["confirmation_required_effects"]:
            return "confirmation"
        raise error("permission_denied", f"effect {effect} has no policy")

    # ------------------------------------------------------------------
    def new_proposal_id(self) -> str:
        with self.db.transaction() as conn:
            return next_id(conn, "proposal", prefix="prop_", width=3)

    def binding(
        self,
        *,
        task_id: str,
        proposal_id: str,
        capability: str,
        version: str,
        arguments: Mapping[str, Any],
        skill_id: str,
        registry_version: str,
        question_id: str,
        question_version: int,
        authorization_revision: int,
        expires_at: str,
    ) -> dict[str, Any]:
        return {
            "task_id": task_id,
            "proposal_id": proposal_id,
            "capability": capability,
            "version": version,
            "arguments_hash": arguments_hash(arguments),
            "skill_id": skill_id,
            "registry_version": registry_version,
            "question_id": question_id,
            "question_version": question_version,
            "authorization_revision": authorization_revision,
            "expires_at": expires_at,
        }

    def token_for(self, binding: Mapping[str, Any]) -> str:
        return hmac.new(self.secret, serialize_canonical(binding).encode("utf-8"), hashlib.sha256).hexdigest()

    def park(
        self,
        *,
        proposal_id: str,
        task_id: str,
        skill_id: str,
        call: Mapping[str, Any],
        registry_version: str,
        question_id: str,
        question_version: int,
        authorization_revision: int,
    ) -> dict[str, Any]:
        from datetime import timedelta

        from runtime.clock import to_iso

        expires_at = to_iso(self.clock.now() + timedelta(seconds=self.ttl_s))
        binding = self.binding(
            task_id=task_id,
            proposal_id=proposal_id,
            capability=call["name"],
            version=call["version"],
            arguments=call["arguments"],
            skill_id=skill_id,
            registry_version=registry_version,
            question_id=question_id,
            question_version=question_version,
            authorization_revision=authorization_revision,
            expires_at=expires_at,
        )
        token_hash = hashlib.sha256(self.token_for(binding).encode("utf-8")).hexdigest()
        with self.db.transaction() as conn:
            conn.execute(
                """INSERT INTO proposals(proposal_id, task_id, question_id, skill_id, call, arguments_hash,
                                          token_hash, registry_version, authorization_revision, expires_at,
                                          status, created_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
                (
                    proposal_id,
                    task_id,
                    question_id,
                    skill_id,
                    json.dumps(call, ensure_ascii=False, sort_keys=True),
                    binding["arguments_hash"],
                    token_hash,
                    registry_version,
                    authorization_revision,
                    expires_at,
                    self.clock.now_iso(),
                ),
            )
        return self.get(proposal_id)

    def get(self, proposal_id: str) -> dict[str, Any] | None:
        row = self.db.conn.execute("SELECT * FROM proposals WHERE proposal_id = ?", (proposal_id,)).fetchone()
        if row is None:
            return None
        proposal = dict(row)
        proposal["call"] = json.loads(proposal["call"])
        return proposal

    def by_question(self, question_id: str) -> dict[str, Any] | None:
        row = self.db.conn.execute("SELECT proposal_id FROM proposals WHERE question_id = ?", (question_id,)).fetchone()
        return self.get(row["proposal_id"]) if row else None

    # ------------------------------------------------------------------
    def verify(
        self,
        *,
        question_id: str,
        question_version: int,
        registry_version: str,
        task_revision: int,
    ) -> dict[str, Any]:
        proposal = self.by_question(question_id)
        if proposal is None:
            raise error("permission_denied", "no pending proposal for question")
        if proposal["status"] != "pending":
            raise error("permission_denied", f"proposal is {proposal['status']}")
        if proposal["registry_version"] != registry_version:
            raise error("registry_version_mismatch", "registry changed since proposal")
        if int(proposal["authorization_revision"]) != task_revision:
            raise error("permission_denied", "task changed outside the reply transaction")
        if parse_iso(proposal["expires_at"]) <= self.clock.now():
            raise error("permission_denied", "confirmation expired")
        binding = self.binding(
            task_id=proposal["task_id"],
            proposal_id=proposal["proposal_id"],
            capability=proposal["call"]["name"],
            version=proposal["call"]["version"],
            arguments=proposal["call"]["arguments"],
            skill_id=proposal["skill_id"],
            registry_version=proposal["registry_version"],
            question_id=question_id,
            question_version=int(question_version),
            authorization_revision=int(proposal["authorization_revision"]),
            expires_at=proposal["expires_at"],
        )
        expected = hashlib.sha256(self.token_for(binding).encode("utf-8")).hexdigest()
        if not hmac.compare_digest(expected, proposal["token_hash"]):
            raise error("permission_denied", "confirmation binding mismatch")
        return proposal

    def consume(self, conn: sqlite3.Connection, proposal_id: str) -> None:
        row = conn.execute("SELECT status FROM proposals WHERE proposal_id = ?", (proposal_id,)).fetchone()
        if row is None or row["status"] != "pending":
            raise error("permission_denied", "confirmation token already used or cancelled")
        conn.execute(
            "UPDATE proposals SET status = 'consumed' WHERE proposal_id = ?", (proposal_id,)
        )
        conn.execute(
            "UPDATE proposals SET status = 'cancelled' WHERE task_id = (SELECT task_id FROM proposals WHERE proposal_id = ?) AND proposal_id != ? AND status = 'pending'",
            (proposal_id, proposal_id),
        )

    def cancel_for_task(self, task_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute("UPDATE proposals SET status = 'cancelled' WHERE task_id = ? AND status = 'pending'", (task_id,))
