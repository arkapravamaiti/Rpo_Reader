"""Persistent SQLite storage for repository-isolated AI assistant conversations."""

from __future__ import annotations

import json
import uuid

from repomind.contracts import (
    AssistantConversationRecord,
    AssistantMessageRecord,
    ValidatedCitation,
    utc_now,
)
from repomind.storage.database import DatabaseManager


class ConversationStore:
    """Manages assistant_conversations and assistant_messages strictly scoped per repository."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        with self.db.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS assistant_conversations (
                    id TEXT PRIMARY KEY,
                    repository_id TEXT NOT NULL,
                    snapshot_id TEXT,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS assistant_messages (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL,
                    repository_id TEXT NOT NULL,
                    snapshot_id TEXT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    intent TEXT,
                    workflow TEXT,
                    mode TEXT,
                    model TEXT,
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    citations_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (conversation_id) REFERENCES assistant_conversations(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_assistant_conv_repo
                    ON assistant_conversations(repository_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_assistant_msg_conv
                    ON assistant_messages(conversation_id, created_at ASC);
                """
            )

    def create_conversation(
        self,
        repository_id: str,
        *,
        title: str = "New conversation",
        snapshot_id: str | None = None,
    ) -> AssistantConversationRecord:
        now = utc_now().isoformat()
        conv_id = f"conv-{uuid.uuid4().hex[:16]}"
        clean_title = (title.strip() or "New conversation")[:120]
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO assistant_conversations (id, repository_id, snapshot_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (conv_id, repository_id, snapshot_id, clean_title, now, now),
            )
        return AssistantConversationRecord(
            id=conv_id,
            repository_id=repository_id,
            snapshot_id=snapshot_id,
            title=clean_title,
            message_count=0,
            created_at=now,
            updated_at=now,
        )

    def list_conversations(
        self,
        repository_id: str,
        *,
        query: str | None = None,
        limit: int = 50,
    ) -> list[AssistantConversationRecord]:
        needle = (query or "").strip().lower()
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT c.id, c.repository_id, c.snapshot_id, c.title, c.created_at, c.updated_at,
                       (SELECT COUNT(*) FROM assistant_messages m WHERE m.conversation_id = c.id) AS message_count
                FROM assistant_conversations c
                WHERE c.repository_id = ?
                ORDER BY c.updated_at DESC
                LIMIT ?
                """,
                (repository_id, limit),
            ).fetchall()
        results: list[AssistantConversationRecord] = []
        for r in rows:
            if needle and needle not in (r["title"] or "").lower():
                continue
            results.append(
                AssistantConversationRecord(
                    id=r["id"],
                    repository_id=r["repository_id"],
                    snapshot_id=r["snapshot_id"],
                    title=r["title"],
                    message_count=int(r["message_count"] or 0),
                    created_at=r["created_at"],
                    updated_at=r["updated_at"],
                )
            )
        return results

    def get_conversation(
        self,
        repository_id: str,
        conversation_id: str,
    ) -> AssistantConversationRecord | None:
        with self.db.connect() as conn:
            r = conn.execute(
                """
                SELECT c.id, c.repository_id, c.snapshot_id, c.title, c.created_at, c.updated_at,
                       (SELECT COUNT(*) FROM assistant_messages m WHERE m.conversation_id = c.id) AS message_count
                FROM assistant_conversations c
                WHERE c.id = ? AND c.repository_id = ?
                """,
                (conversation_id, repository_id),
            ).fetchone()
        if r is None:
            return None
        return AssistantConversationRecord(
            id=r["id"],
            repository_id=r["repository_id"],
            snapshot_id=r["snapshot_id"],
            title=r["title"],
            message_count=int(r["message_count"] or 0),
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )

    def rename_conversation(
        self,
        repository_id: str,
        conversation_id: str,
        title: str,
    ) -> AssistantConversationRecord | None:
        clean_title = (title.strip() or "Untitled conversation")[:120]
        now = utc_now().isoformat()
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                UPDATE assistant_conversations
                SET title = ?, updated_at = ?
                WHERE id = ? AND repository_id = ?
                """,
                (clean_title, now, conversation_id, repository_id),
            )
            if cur.rowcount == 0:
                return None
        return self.get_conversation(repository_id, conversation_id)

    def delete_conversation(self, repository_id: str, conversation_id: str) -> bool:
        with self.db.connect() as conn:
            cur = conn.execute(
                "DELETE FROM assistant_conversations WHERE id = ? AND repository_id = ?",
                (conversation_id, repository_id),
            )
            return cur.rowcount > 0

    def append_message(
        self,
        *,
        conversation_id: str,
        repository_id: str,
        snapshot_id: str | None,
        role: str,
        content: str,
        intent: str | None = None,
        workflow: str | None = None,
        mode: str | None = None,
        model: str | None = None,
        prompt_tokens: int = 0,
        citations: list[ValidatedCitation] | None = None,
    ) -> AssistantMessageRecord:
        now = utc_now().isoformat()
        msg_id = f"msg-{uuid.uuid4().hex[:16]}"
        cites_json = json.dumps([c.model_dump(mode="json") for c in (citations or [])])
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO assistant_messages (
                    id, conversation_id, repository_id, snapshot_id, role, content,
                    intent, workflow, mode, model, prompt_tokens, citations_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg_id,
                    conversation_id,
                    repository_id,
                    snapshot_id,
                    role,
                    content,
                    intent,
                    workflow,
                    mode,
                    model,
                    prompt_tokens,
                    cites_json,
                    now,
                ),
            )
            conn.execute(
                "UPDATE assistant_conversations SET updated_at = ? WHERE id = ? AND repository_id = ?",
                (now, conversation_id, repository_id),
            )
        return AssistantMessageRecord(
            id=msg_id,
            conversation_id=conversation_id,
            repository_id=repository_id,
            snapshot_id=snapshot_id,
            role=role,
            content=content,
            intent=intent,
            workflow=workflow,
            mode=mode,
            model=model,
            prompt_tokens=prompt_tokens,
            citations=citations or [],
            created_at=now,
        )

    def list_messages(
        self,
        repository_id: str,
        conversation_id: str,
    ) -> list[AssistantMessageRecord]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, conversation_id, repository_id, snapshot_id, role, content,
                       intent, workflow, mode, model, prompt_tokens, citations_json, created_at
                FROM assistant_messages
                WHERE repository_id = ? AND conversation_id = ?
                ORDER BY created_at ASC
                """,
                (repository_id, conversation_id),
            ).fetchall()
        out: list[AssistantMessageRecord] = []
        for r in rows:
            raw_cites = json.loads(r["citations_json"] or "[]")
            out.append(
                AssistantMessageRecord(
                    id=r["id"],
                    conversation_id=r["conversation_id"],
                    repository_id=r["repository_id"],
                    snapshot_id=r["snapshot_id"],
                    role=r["role"],
                    content=r["content"],
                    intent=r["intent"],
                    workflow=r["workflow"],
                    mode=r["mode"],
                    model=r["model"],
                    prompt_tokens=int(r["prompt_tokens"] or 0),
                    citations=[ValidatedCitation.model_validate(c) for c in raw_cites],
                    created_at=r["created_at"],
                )
            )
        return out
