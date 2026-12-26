"""Base SQLite locale (`second_brain.db`) pour conversations, messages et traces d'agents.

Zéro serveur externe : utilise `sqlite3` natif avec mode WAL pour la fiabilité et
les lectures concurrentes depuis FastAPI.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app.config import DATA_DIR
from app.core.events import AgentRunTrace, Message, ToolTrace, UsageStats, utc_now_iso

DEFAULT_DB_PATH = DATA_DIR / "second_brain.db"


class ConversationSummary(BaseModel):
    id: str
    agent_id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0


class StoredMessage(BaseModel):
    id: int
    conversation_id: str
    role: str
    content: str
    created_at: str
    attachments: list[dict[str, Any]] = Field(default_factory=list)


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    attachments_json TEXT NOT NULL DEFAULT '[]',
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_messages_conv
    ON messages (conversation_id, id);

CREATE TABLE IF NOT EXISTS agent_traces (
    run_id TEXT PRIMARY KEY,
    conversation_id TEXT,
    agent_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    is_local INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    steps INTEGER NOT NULL,
    final_text TEXT NOT NULL,
    stopped_reason TEXT NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    tool_traces_json TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS idx_traces_started
    ON agent_traces (started_at DESC);
"""


class Database:
    """Wrapper léger et lisible autour de SQLite (`second_brain.db`)."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)
            # Migration douce si la base existait déjà sans `attachments_json`
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(messages)").fetchall()
            }
            if "attachments_json" not in cols:
                conn.execute(
                    "ALTER TABLE messages ADD COLUMN attachments_json TEXT NOT NULL DEFAULT '[]'"
                )

    # ------------------------------------------------------------------
    # Conversations & Messages
    # ------------------------------------------------------------------

    def create_conversation(
        self,
        agent_id: str,
        title: str,
        *,
        conversation_id: str | None = None,
    ) -> ConversationSummary:
        cid = conversation_id or f"conv_{uuid.uuid4().hex[:12]}"
        now = utc_now_iso()
        clean_title = (title.strip() or f"Session {agent_id}")[:120]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO conversations (id, agent_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (cid, agent_id, clean_title, now, now),
            )
        return ConversationSummary(
            id=cid,
            agent_id=agent_id,
            title=clean_title,
            created_at=now,
            updated_at=now,
            message_count=0,
        )

    def get_conversation(self, conversation_id: str) -> ConversationSummary | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT c.id, c.agent_id, c.title, c.created_at, c.updated_at,
                       COUNT(m.id) AS message_count
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                WHERE c.id = ?
                GROUP BY c.id
                """,
                (conversation_id,),
            ).fetchone()
        if row is None:
            return None
        return ConversationSummary(**dict(row))

    def list_conversations(
        self,
        *,
        agent_id: str | None = None,
        limit: int = 30,
    ) -> list[ConversationSummary]:
        with self._connect() as conn:
            if agent_id:
                rows = conn.execute(
                    """
                    SELECT c.id, c.agent_id, c.title, c.created_at, c.updated_at,
                           COUNT(m.id) AS message_count
                    FROM conversations c
                    LEFT JOIN messages m ON m.conversation_id = c.id
                    WHERE c.agent_id = ?
                    GROUP BY c.id
                    ORDER BY c.updated_at DESC
                    LIMIT ?
                    """,
                    (agent_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT c.id, c.agent_id, c.title, c.created_at, c.updated_at,
                           COUNT(m.id) AS message_count
                    FROM conversations c
                    LEFT JOIN messages m ON m.conversation_id = c.id
                    GROUP BY c.id
                    ORDER BY c.updated_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [ConversationSummary(**dict(r)) for r in rows]

    def delete_conversation(self, conversation_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
            return cur.rowcount > 0

    def append_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        *,
        attachments: list[dict[str, Any]] | None = None,
    ) -> StoredMessage:
        now = utc_now_iso()
        att_list = attachments or []
        att_json = json.dumps(att_list, ensure_ascii=False)
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO messages (conversation_id, role, content, created_at, attachments_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (conversation_id, role, content, now, att_json),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (now, conversation_id),
            )
            msg_id = int(cur.lastrowid or 0)
        return StoredMessage(
            id=msg_id,
            conversation_id=conversation_id,
            role=role,
            content=content,
            created_at=now,
            attachments=att_list,
        )

    def get_messages(self, conversation_id: str, *, limit: int = 50) -> list[StoredMessage]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, conversation_id, role, content, created_at, attachments_json
                FROM messages
                WHERE conversation_id = ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (conversation_id, limit),
            ).fetchall()
        out: list[StoredMessage] = []
        for r in rows:
            raw_att = json.loads(r["attachments_json"] or "[]")
            out.append(
                StoredMessage(
                    id=int(r["id"]),
                    conversation_id=r["conversation_id"],
                    role=r["role"],
                    content=r["content"],
                    created_at=r["created_at"],
                    attachments=raw_att if isinstance(raw_att, list) else [],
                )
            )
        return out

    def get_recent_llm_history(
        self,
        conversation_id: str,
        *,
        limit: int = 16,
    ) -> list[Message]:
        """Retourne les N derniers échanges au format `Message` pour `AgentRunner`."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT role, content FROM (
                    SELECT id, role, content
                    FROM messages
                    WHERE conversation_id = ? AND role IN ('user', 'assistant')
                    ORDER BY id DESC
                    LIMIT ?
                ) ORDER BY id ASC
                """,
                (conversation_id, limit),
            ).fetchall()
        return [Message(role=r["role"], content=r["content"]) for r in rows]

    # ------------------------------------------------------------------
    # Traces d'exécution (Agent Inspector)
    # ------------------------------------------------------------------

    def save_trace(
        self,
        trace: AgentRunTrace,
        *,
        conversation_id: str | None = None,
    ) -> None:
        tool_traces_json = json.dumps(
            [t.model_dump() for t in trace.tool_traces],
            ensure_ascii=False,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_traces (
                    run_id, conversation_id, agent_id, provider, model, is_local,
                    started_at, duration_ms, steps, final_text, stopped_reason,
                    prompt_tokens, completion_tokens, total_tokens, tool_traces_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trace.run_id,
                    conversation_id,
                    trace.agent_id,
                    trace.provider,
                    trace.model,
                    1 if trace.is_local else 0,
                    trace.started_at,
                    trace.duration_ms,
                    trace.steps,
                    trace.final_text,
                    trace.stopped_reason,
                    trace.usage.prompt_tokens,
                    trace.usage.completion_tokens,
                    trace.usage.total_tokens,
                    tool_traces_json,
                ),
            )

    def list_traces(
        self,
        *,
        agent_id: str | None = None,
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if agent_id:
                rows = conn.execute(
                    """
                    SELECT * FROM agent_traces
                    WHERE agent_id = ?
                    ORDER BY started_at DESC
                    LIMIT ?
                    """,
                    (agent_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM agent_traces
                    ORDER BY started_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [_row_to_trace_dict(r) for r in rows]

    def get_trace(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_traces WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        return _row_to_trace_dict(row)

    def delete_trace(self, run_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM agent_traces WHERE run_id = ?", (run_id,))
            return cur.rowcount > 0

    def clear_traces(self, *, agent_id: str | None = None) -> int:
        with self._connect() as conn:
            if agent_id:
                cur = conn.execute(
                    "DELETE FROM agent_traces WHERE agent_id = ?",
                    (agent_id,),
                )
            else:
                cur = conn.execute("DELETE FROM agent_traces")
            return cur.rowcount


def _row_to_trace_dict(row: sqlite3.Row) -> dict[str, Any]:
    raw_tools = json.loads(row["tool_traces_json"] or "[]")
    trace = AgentRunTrace(
        run_id=row["run_id"],
        agent_id=row["agent_id"],
        provider=row["provider"],
        model=row["model"],
        is_local=bool(row["is_local"]),
        started_at=row["started_at"],
        duration_ms=int(row["duration_ms"]),
        steps=int(row["steps"]),
        final_text=row["final_text"],
        stopped_reason=row["stopped_reason"],
        usage=UsageStats(
            prompt_tokens=int(row["prompt_tokens"]),
            completion_tokens=int(row["completion_tokens"]),
            total_tokens=int(row["total_tokens"]),
        ),
        tool_traces=[ToolTrace.model_validate(t) for t in raw_tools],
    )
    out = trace.model_dump()
    out["conversation_id"] = row["conversation_id"]
    return out
