"""
DARCK ASCENSION CHAT — Persistent SQLite Storage (Phase 11)

Tables: chat_conversations, chat_messages, chat_attachments, chat_runs,
chat_ghost_tasks, chat_simulations. Uses WAL mode and one connection per call so
streaming worker threads and Flask request threads never share a connection.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .models import utc_now_iso

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_conversations (
    conversation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT 'Új beszélgetés',
    title_auto INTEGER NOT NULL DEFAULT 1,
    mode TEXT NOT NULL DEFAULT 'chat',
    provider TEXT NOT NULL DEFAULT 'local',
    model TEXT NOT NULL DEFAULT 'darck-local-hu',
    pinned INTEGER NOT NULL DEFAULT 0,
    archived INTEGER NOT NULL DEFAULT 0,
    message_count INTEGER NOT NULL DEFAULT 0,
    preview TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_message_at TEXT
);

CREATE TABLE IF NOT EXISTS chat_messages (
    message_id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES chat_conversations(conversation_id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system', 'tool')),
    content TEXT NOT NULL DEFAULT '',
    content_format TEXT NOT NULL DEFAULT 'markdown',
    status TEXT NOT NULL DEFAULT 'complete',
    provider TEXT,
    model TEXT,
    latency_ms REAL,
    first_token_ms REAL,
    tokens_prompt INTEGER,
    tokens_completion INTEGER,
    tokens_total INTEGER,
    error TEXT,
    parent_message_id INTEGER,
    regenerate_of INTEGER,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_conversation ON chat_messages(conversation_id, message_id);

CREATE TABLE IF NOT EXISTS chat_attachments (
    attachment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    upload_id TEXT NOT NULL UNIQUE,
    conversation_id INTEGER REFERENCES chat_conversations(conversation_id) ON DELETE CASCADE,
    message_id INTEGER REFERENCES chat_messages(message_id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    mime TEXT NOT NULL DEFAULT 'application/octet-stream',
    kind TEXT NOT NULL DEFAULT 'other',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL DEFAULT '',
    width INTEGER,
    height INTEGER,
    extracted_text TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_attachments_conversation ON chat_attachments(conversation_id);
CREATE INDEX IF NOT EXISTS idx_chat_attachments_message ON chat_attachments(message_id);

CREATE TABLE IF NOT EXISTS chat_runs (
    run_id TEXT PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES chat_conversations(conversation_id) ON DELETE CASCADE,
    user_message_id INTEGER,
    assistant_message_id INTEGER NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'chat',
    status TEXT NOT NULL DEFAULT 'pending',
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    started_at TEXT,
    completed_at TEXT,
    first_token_ms REAL,
    duration_ms REAL,
    tokens_prompt INTEGER,
    tokens_completion INTEGER,
    tokens_total INTEGER,
    error TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_runs_conversation ON chat_runs(conversation_id, created_at);

CREATE TABLE IF NOT EXISTS chat_ghost_tasks (
    task_id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER REFERENCES chat_conversations(conversation_id) ON DELETE CASCADE,
    goal TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'auto',
    status TEXT NOT NULL DEFAULT 'queued',
    current_step TEXT NOT NULL DEFAULT '',
    steps_json TEXT NOT NULL DEFAULT '[]',
    result TEXT NOT NULL DEFAULT '',
    error TEXT,
    message_id INTEGER,
    created_by TEXT NOT NULL DEFAULT 'operator',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_chat_ghost_conversation ON chat_ghost_tasks(conversation_id, task_id);

CREATE TABLE IF NOT EXISTS chat_simulations (
    simulation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER REFERENCES chat_conversations(conversation_id) ON DELETE CASCADE,
    scenario TEXT NOT NULL,
    iterations INTEGER NOT NULL DEFAULT 2000,
    status TEXT NOT NULL DEFAULT 'completed',
    input_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT NOT NULL DEFAULT '{}',
    summary TEXT NOT NULL DEFAULT '',
    message_id INTEGER,
    created_by TEXT NOT NULL DEFAULT 'operator',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_sim_conversation ON chat_simulations(conversation_id, simulation_id);
"""


def _loads(raw: Any, fallback: Any = None) -> Any:
    if raw is None or raw == "":
        return {} if fallback is None else fallback
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return {} if fallback is None else fallback


def _dumps(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, default=str)


class ChatStorage:
    """SQLite persistence for all Ascension Chat state."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.schema_version = SCHEMA_VERSION
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 15000")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("PRAGMA journal_mode = WAL")
                conn.execute("PRAGMA synchronous = NORMAL")
                conn.executescript(_SCHEMA)
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                conn.commit()
            finally:
                conn.close()

    def close(self) -> None:
        """SQLite connections are short-lived; nothing persistent to close."""
        return None

    # ------------------------------------------------------------------
    # Row converters
    # ------------------------------------------------------------------

    @staticmethod
    def _conv(obj: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        if obj is None:
            return None
        return dict(obj)

    @classmethod
    def _conversation(cls, row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        data = cls._conv(row)
        if data is None:
            return None
        data["title_auto"] = bool(data.get("title_auto"))
        data["pinned"] = bool(data.get("pinned"))
        data["archived"] = bool(data.get("archived"))
        data["metadata"] = _loads(data.pop("metadata_json", "{}"))
        return data

    @classmethod
    def _message(cls, row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        data = cls._conv(row)
        if data is None:
            return None
        data["metadata"] = _loads(data.pop("metadata_json", "{}"))
        return data

    @classmethod
    def _attachment(cls, row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        data = cls._conv(row)
        if data is None:
            return None
        data["metadata"] = _loads(data.pop("metadata_json", "{}"))
        return data

    @classmethod
    def _run(cls, row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        data = cls._conv(row)
        if data is None:
            return None
        data["cancel_requested"] = bool(data.get("cancel_requested"))
        data["metadata"] = _loads(data.pop("metadata_json", "{}"))
        return data

    @classmethod
    def _task(cls, row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        data = cls._conv(row)
        if data is None:
            return None
        data["metadata"] = _loads(data.pop("metadata_json", "{}"))
        data["steps"] = _loads(data.pop("steps_json", "[]"), fallback=[])
        return data

    @classmethod
    def _simulation(cls, row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        data = cls._conv(row)
        if data is None:
            return None
        data["input"] = _loads(data.pop("input_json", "{}"))
        data["result"] = _loads(data.pop("result_json", "{}"))
        return data

    # ------------------------------------------------------------------
    # Conversations
    # ------------------------------------------------------------------

    def create_conversation(
        self,
        title: str = "Új beszélgetés",
        provider: str = "local",
        model: str = "darck-local-hu",
        mode: str = "chat",
        title_auto: bool = True,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """INSERT INTO chat_conversations
                       (title, title_auto, mode, provider, model, metadata_json, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (title, int(title_auto), mode, provider, model, _dumps(metadata), now, now),
                )
                conn.commit()
                cid = int(cur.lastrowid)
            finally:
                conn.close()
        return self.get_conversation(cid) or {}

    def get_conversation(
        self,
        conversation_id: int,
        include_messages: bool = False,
        include_attachments: bool = True,
        include_tasks: bool = False,
        include_simulations: bool = False,
    ) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM chat_conversations WHERE conversation_id = ?", (conversation_id,)
            ).fetchone()
            conv = self._conversation(row)
            if conv is None:
                return None
            if include_messages:
                msgs = conn.execute(
                    "SELECT * FROM chat_messages WHERE conversation_id = ? ORDER BY message_id ASC",
                    (conversation_id,),
                ).fetchall()
                conv["messages"] = [self._message(m) for m in msgs]
                if include_attachments:
                    atts = conn.execute(
                        "SELECT * FROM chat_attachments WHERE conversation_id = ? ORDER BY attachment_id ASC",
                        (conversation_id,),
                    ).fetchall()
                    conv["attachments"] = [self._attachment(a) for a in atts]
            if include_tasks:
                conv["ghost_tasks"] = self.list_ghost_tasks(conversation_id=conversation_id, limit=20)
            if include_simulations:
                conv["simulations"] = self.list_simulations(conversation_id=conversation_id, limit=20)
            return conv
        finally:
            conn.close()

    def list_conversations(self, query: Optional[str] = None, limit: int = 50, offset: int = 0) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit), 200))
        offset = max(0, int(offset))
        q = (query or "").strip()
        conn = self._connect()
        try:
            if q:
                like = f"%{q}%"
                rows = conn.execute(
                    """SELECT c.* FROM chat_conversations c
                       WHERE c.title LIKE ? COLLATE NOCASE
                          OR c.preview LIKE ? COLLATE NOCASE
                          OR EXISTS (
                              SELECT 1 FROM chat_messages m
                              WHERE m.conversation_id = c.conversation_id
                                AND m.content LIKE ? COLLATE NOCASE
                          )
                       ORDER BY c.pinned DESC, COALESCE(c.last_message_at, c.updated_at) DESC, c.conversation_id DESC
                       LIMIT ? OFFSET ?""",
                    (like, like, like, limit, offset),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT * FROM chat_conversations
                       ORDER BY pinned DESC, COALESCE(last_message_at, updated_at) DESC, conversation_id DESC
                       LIMIT ? OFFSET ?""",
                    (limit, offset),
                ).fetchall()
            return [self._conversation(r) for r in rows]
        finally:
            conn.close()

    def update_conversation(self, conversation_id: int, **fields: Any) -> Optional[Dict[str, Any]]:
        allowed = {
            "title", "title_auto", "mode", "provider", "model", "pinned", "archived",
            "message_count", "preview", "metadata", "last_message_at", "updated_at",
        }
        sets: List[str] = []
        params: List[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key == "metadata":
                sets.append("metadata_json = ?")
                params.append(_dumps(value))
            elif key in ("title_auto", "pinned", "archived"):
                sets.append(f"{key} = ?")
                params.append(int(bool(value)))
            else:
                sets.append(f"{key} = ?")
                params.append(value)
        if not sets:
            return self.get_conversation(conversation_id)
        sets.append("updated_at = ?")
        params.append(utc_now_iso())
        params.append(conversation_id)
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    f"UPDATE chat_conversations SET {', '.join(sets)} WHERE conversation_id = ?", params
                )
                conn.commit()
                if cur.rowcount == 0:
                    return None
            finally:
                conn.close()
        return self.get_conversation(conversation_id)

    def rename_conversation(self, conversation_id: int, title: str) -> Optional[Dict[str, Any]]:
        return self.update_conversation(conversation_id, title=title, title_auto=False)

    def delete_conversation(self, conversation_id: int) -> Optional[List[str]]:
        """Delete a conversation and return relative attachment paths that should be unlinked."""
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT conversation_id FROM chat_conversations WHERE conversation_id = ?",
                    (conversation_id,),
                ).fetchone()
                if row is None:
                    return None
                atts = conn.execute(
                    "SELECT rel_path FROM chat_attachments WHERE conversation_id = ?", (conversation_id,)
                ).fetchall()
                paths = [str(a["rel_path"]) for a in atts]
                conn.execute("DELETE FROM chat_conversations WHERE conversation_id = ?", (conversation_id,))
                conn.commit()
                return paths
            finally:
                conn.close()

    def refresh_conversation_summary(self, conversation_id: int) -> Optional[Dict[str, Any]]:
        """Recalculate message_count and preview from stored messages."""
        now = utc_now_iso()
        conn = self._connect()
        try:
            count_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM chat_messages WHERE conversation_id = ?", (conversation_id,)
            ).fetchone()
            last = conn.execute(
                """SELECT content, role, created_at FROM chat_messages
                   WHERE conversation_id = ? AND role IN ('user','assistant') AND content != ''
                   ORDER BY message_id DESC LIMIT 1""",
                (conversation_id,),
            ).fetchone()
            preview = ""
            if last is not None:
                preview = " ".join(str(last["content"]).split())[:180]
            cur = conn.execute(
                """UPDATE chat_conversations
                   SET message_count = ?, preview = ?, updated_at = ?, last_message_at = COALESCE(?, last_message_at)
                   WHERE conversation_id = ?""",
                (int(count_row["cnt"]), preview, now, last["created_at"] if last is not None else None, conversation_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
        finally:
            conn.close()
        return self.get_conversation(conversation_id)

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------

    def create_message(
        self,
        conversation_id: int,
        role: str,
        content: str = "",
        status: str = "complete",
        provider: Optional[str] = None,
        model: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        content_format: str = "markdown",
        parent_message_id: Optional[int] = None,
        regenerate_of: Optional[int] = None,
        error: Optional[str] = None,
        latency_ms: Optional[float] = None,
        first_token_ms: Optional[float] = None,
        tokens_prompt: Optional[int] = None,
        tokens_completion: Optional[int] = None,
        tokens_total: Optional[int] = None,
        completed_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """INSERT INTO chat_messages
                       (conversation_id, role, content, content_format, status, provider, model,
                        latency_ms, first_token_ms, tokens_prompt, tokens_completion, tokens_total,
                        error, parent_message_id, regenerate_of, metadata_json, created_at, updated_at, completed_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        conversation_id, role, content, content_format, status, provider, model,
                        latency_ms, first_token_ms, tokens_prompt, tokens_completion, tokens_total,
                        error, parent_message_id, regenerate_of, _dumps(metadata), now, now, completed_at,
                    ),
                )
                mid = int(cur.lastrowid)
                conn.commit()
            finally:
                conn.close()
        self.refresh_conversation_summary(conversation_id)
        return self.get_message(mid) or {}

    def get_message(self, message_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM chat_messages WHERE message_id = ?", (message_id,)).fetchone()
            msg = self._message(row)
            if msg is not None:
                atts = conn.execute(
                    "SELECT * FROM chat_attachments WHERE message_id = ? ORDER BY attachment_id ASC", (message_id,)
                ).fetchall()
                msg["attachments"] = [self._attachment(a) for a in atts]
            return msg
        finally:
            conn.close()

    def list_messages(self, conversation_id: int, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            if limit is not None and int(limit) > 0:
                rows = conn.execute(
                    """SELECT * FROM (SELECT * FROM chat_messages WHERE conversation_id = ?
                       ORDER BY message_id DESC LIMIT ?) ORDER BY message_id ASC""",
                    (conversation_id, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM chat_messages WHERE conversation_id = ? ORDER BY message_id ASC",
                    (conversation_id,),
                ).fetchall()
            msgs = [self._message(r) for r in rows]
            if not msgs:
                return []
            ids = [m["message_id"] for m in msgs]
            placeholders = ",".join("?" for _ in ids)
            atts = conn.execute(
                f"SELECT * FROM chat_attachments WHERE message_id IN ({placeholders}) ORDER BY attachment_id ASC",
                ids,
            ).fetchall()
            by_msg: Dict[int, List[Dict[str, Any]]] = {}
            for a in atts:
                by_msg.setdefault(int(a["message_id"]), []).append(self._attachment(a))
            for m in msgs:
                m["attachments"] = by_msg.get(int(m["message_id"]), [])
            return msgs
        finally:
            conn.close()

    def update_message(self, message_id: int, **fields: Any) -> Optional[Dict[str, Any]]:
        allowed = {
            "content", "content_format", "status", "provider", "model", "latency_ms",
            "first_token_ms", "tokens_prompt", "tokens_completion", "tokens_total", "error",
            "metadata", "completed_at", "parent_message_id", "regenerate_of",
        }
        sets: List[str] = []
        params: List[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key == "metadata":
                sets.append("metadata_json = ?")
                params.append(_dumps(value))
            else:
                sets.append(f"{key} = ?")
                params.append(value)
        if not sets:
            return self.get_message(message_id)
        sets.append("updated_at = ?")
        params.append(utc_now_iso())
        params.append(message_id)
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(f"UPDATE chat_messages SET {', '.join(sets)} WHERE message_id = ?", params)
                if cur.rowcount:
                    conv_row = conn.execute(
                        "SELECT conversation_id FROM chat_messages WHERE message_id = ?", (message_id,)
                    ).fetchone()
                else:
                    conv_row = None
                conn.commit()
            finally:
                conn.close()
        if conv_row is not None:
            self.refresh_conversation_summary(int(conv_row["conversation_id"]))
        return self.get_message(message_id)

    def delete_message(self, message_id: int) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT conversation_id FROM chat_messages WHERE message_id = ?", (message_id,)
                ).fetchone()
                if row is None:
                    return False
                conn.execute("DELETE FROM chat_messages WHERE message_id = ?", (message_id,))
                conn.commit()
                conv_id = int(row["conversation_id"])
            finally:
                conn.close()
        self.refresh_conversation_summary(conv_id)
        return True

    def get_previous_user_message(self, message_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            target = conn.execute(
                "SELECT conversation_id, message_id FROM chat_messages WHERE message_id = ?", (message_id,)
            ).fetchone()
            if target is None:
                return None
            row = conn.execute(
                """SELECT * FROM chat_messages
                   WHERE conversation_id = ? AND message_id < ? AND role = 'user'
                   ORDER BY message_id DESC LIMIT 1""",
                (int(target["conversation_id"]), int(target["message_id"])),
            ).fetchone()
            msg = self._message(row)
            if msg is not None:
                atts = conn.execute(
                    "SELECT * FROM chat_attachments WHERE message_id = ? ORDER BY attachment_id ASC",
                    (msg["message_id"],),
                ).fetchall()
                msg["attachments"] = [self._attachment(a) for a in atts]
            return msg
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Attachments
    # ------------------------------------------------------------------

    def create_attachment(
        self,
        upload_id: str,
        filename: str,
        stored_name: str,
        rel_path: str,
        mime: str,
        kind: str,
        size_bytes: int,
        sha256: str,
        conversation_id: Optional[int] = None,
        message_id: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        extracted_text: str = "",
        summary: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """INSERT INTO chat_attachments
                       (upload_id, conversation_id, message_id, filename, stored_name, rel_path, mime, kind,
                        size_bytes, sha256, width, height, extracted_text, summary, metadata_json, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        upload_id, conversation_id, message_id, filename, stored_name, rel_path, mime, kind,
                        size_bytes, sha256, width, height, extracted_text, summary, _dumps(metadata), now,
                    ),
                )
                aid = int(cur.lastrowid)
                conn.commit()
            finally:
                conn.close()
        return self.get_attachment(aid) or {}

    def get_attachment(self, attachment_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM chat_attachments WHERE attachment_id = ?", (attachment_id,)
            ).fetchone()
            return self._attachment(row)
        finally:
            conn.close()

    def list_attachments_for_conversation(self, conversation_id: int) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM chat_attachments WHERE conversation_id = ? ORDER BY attachment_id ASC",
                (conversation_id,),
            ).fetchall()
            return [self._attachment(r) for r in rows]
        finally:
            conn.close()

    def bind_attachments_to_message(
        self, attachment_ids: Iterable[int], conversation_id: int, message_id: int
    ) -> List[Dict[str, Any]]:
        ids = [int(a) for a in attachment_ids]
        if not ids:
            return []
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                for aid in ids:
                    att = conn.execute(
                        "SELECT conversation_id, message_id FROM chat_attachments WHERE attachment_id = ?", (aid,)
                    ).fetchone()
                    if att is None:
                        raise ValueError(f"Attachment #{aid} not found.")
                    if att["message_id"] is not None and int(att["message_id"]) != int(message_id):
                        raise ValueError(f"Attachment #{aid} is already linked to another message.")
                    if att["conversation_id"] is not None and int(att["conversation_id"]) != int(conversation_id):
                        raise ValueError(f"Attachment #{aid} belongs to another conversation.")
                for aid in ids:
                    conn.execute(
                        """UPDATE chat_attachments SET conversation_id = ?, message_id = ?
                           WHERE attachment_id = ?""",
                        (conversation_id, message_id, aid),
                    )
                conn.commit()
            finally:
                conn.close()
        return [a for a in (self.get_attachment(i) for i in ids) if a is not None]

    def update_attachment_fields(self, attachment_id: int, **fields: Any) -> Optional[Dict[str, Any]]:
        allowed = {"conversation_id", "message_id", "summary", "extracted_text", "metadata"}
        sets: List[str] = []
        params: List[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key == "metadata":
                sets.append("metadata_json = ?")
                params.append(_dumps(value))
            else:
                sets.append(f"{key} = ?")
                params.append(value)
        if not sets:
            return self.get_attachment(attachment_id)
        params.append(attachment_id)
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(f"UPDATE chat_attachments SET {', '.join(sets)} WHERE attachment_id = ?", params)
                conn.commit()
            finally:
                conn.close()
        return self.get_attachment(attachment_id)

    def delete_unlinked_attachment(self, attachment_id: int) -> Optional[Dict[str, Any]]:
        """Delete an attachment only when it is not yet linked to a message."""
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM chat_attachments WHERE attachment_id = ?", (attachment_id,)
                ).fetchone()
                if row is None:
                    return None
                att = self._attachment(row)
                if att is not None and att.get("message_id") is not None:
                    raise ValueError("A message-hez már hozzákapcsolt melléklet nem törölhető.")
                conn.execute("DELETE FROM chat_attachments WHERE attachment_id = ?", (attachment_id,))
                conn.commit()
                return att
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Runs
    # ------------------------------------------------------------------

    def create_run(
        self,
        run_id: str,
        conversation_id: int,
        user_message_id: Optional[int],
        assistant_message_id: int,
        provider: str,
        model: str,
        mode: str = "chat",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """INSERT INTO chat_runs
                       (run_id, conversation_id, user_message_id, assistant_message_id, provider, model, mode,
                        status, metadata_json, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
                    (run_id, conversation_id, user_message_id, assistant_message_id, provider, model, mode, _dumps(metadata), now),
                )
                conn.commit()
            finally:
                conn.close()
        return self.get_run(run_id) or {}

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM chat_runs WHERE run_id = ?", (run_id,)).fetchone()
            return self._run(row)
        finally:
            conn.close()

    def update_run(self, run_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
        allowed = {
            "status", "cancel_requested", "started_at", "completed_at", "first_token_ms",
            "duration_ms", "tokens_prompt", "tokens_completion", "tokens_total", "error", "metadata",
        }
        sets: List[str] = []
        params: List[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key == "metadata":
                sets.append("metadata_json = ?")
                params.append(_dumps(value))
            elif key == "cancel_requested":
                sets.append("cancel_requested = ?")
                params.append(int(bool(value)))
            else:
                sets.append(f"{key} = ?")
                params.append(value)
        if not sets:
            return self.get_run(run_id)
        params.append(run_id)
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(f"UPDATE chat_runs SET {', '.join(sets)} WHERE run_id = ?", params)
                conn.commit()
            finally:
                conn.close()
        return self.get_run(run_id)

    def list_runs(self, conversation_id: Optional[int] = None, limit: int = 50) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            if conversation_id is None:
                rows = conn.execute(
                    "SELECT * FROM chat_runs ORDER BY created_at DESC LIMIT ?", (int(limit),)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM chat_runs WHERE conversation_id = ? ORDER BY created_at DESC LIMIT ?",
                    (conversation_id, int(limit)),
                ).fetchall()
            return [self._run(r) for r in rows]
        finally:
            conn.close()

    def recover_interrupted(self) -> Dict[str, int]:
        """After an unclean shutdown, mark pending/streaming runs and tasks as interrupted."""
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                stale_runs = conn.execute(
                    "SELECT run_id, conversation_id, assistant_message_id FROM chat_runs WHERE status IN ('pending','streaming')"
                ).fetchall()
                for r in stale_runs:
                    conn.execute(
                        "UPDATE chat_runs SET status = 'interrupted', completed_at = ?, error = ? WHERE run_id = ?",
                        (now, "A szerver újraindult, a válaszgenerálás megszakadt.", r["run_id"]),
                    )
                    conn.execute(
                        """UPDATE chat_messages SET status = 'error', error = ?, completed_at = ?, updated_at = ?
                           WHERE message_id = ? AND status IN ('pending','streaming')""",
                        ("A szerver újraindult, a válaszgenerálás megszakadt.", now, now, r["assistant_message_id"]),
                    )
                # Orphan streaming/pending messages without an active run
                orphan = conn.execute(
                    """UPDATE chat_messages SET status = 'error', error = COALESCE(error, ?), completed_at = ?, updated_at = ?
                       WHERE status IN ('pending','streaming')
                         AND message_id NOT IN (SELECT assistant_message_id FROM chat_runs WHERE status IN ('pending','streaming'))""",
                    ("A válaszgenerálás megszakadt.", now, now),
                ).rowcount
                stale_tasks = conn.execute(
                    "SELECT task_id, conversation_id FROM chat_ghost_tasks WHERE status IN ('queued','running')"
                ).fetchall()
                for t in stale_tasks:
                    conn.execute(
                        "UPDATE chat_ghost_tasks SET status = 'failed', error = ?, completed_at = ? WHERE task_id = ?",
                        ("A szerver újraindult, a GHOST AGENT feladat megszakadt.", now, t["task_id"]),
                    )
                conn.commit()
                return {
                    "runs": len(stale_runs),
                    "messages": int(orphan or 0),
                    "ghost_tasks": len(stale_tasks),
                }
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Ghost tasks
    # ------------------------------------------------------------------

    def create_ghost_task(
        self,
        goal: str,
        conversation_id: Optional[int] = None,
        kind: str = "auto",
        created_by: str = "operator",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """INSERT INTO chat_ghost_tasks
                       (conversation_id, goal, kind, status, created_by, metadata_json, created_at)
                       VALUES (?, ?, ?, 'queued', ?, ?, ?)""",
                    (conversation_id, goal, kind, created_by, _dumps(metadata), now),
                )
                tid = int(cur.lastrowid)
                conn.commit()
            finally:
                conn.close()
        return self.get_ghost_task(tid) or {}

    def get_ghost_task(self, task_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM chat_ghost_tasks WHERE task_id = ?", (task_id,)).fetchone()
            return self._task(row)
        finally:
            conn.close()

    def list_ghost_tasks(self, conversation_id: Optional[int] = None, limit: int = 30) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            if conversation_id is None:
                rows = conn.execute(
                    "SELECT * FROM chat_ghost_tasks ORDER BY task_id DESC LIMIT ?", (int(limit),)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM chat_ghost_tasks WHERE conversation_id = ? ORDER BY task_id DESC LIMIT ?",
                    (conversation_id, int(limit)),
                ).fetchall()
            return [self._task(r) for r in rows]
        finally:
            conn.close()

    def update_ghost_task(self, task_id: int, **fields: Any) -> Optional[Dict[str, Any]]:
        allowed = {
            "status", "kind", "current_step", "steps", "result", "error", "message_id",
            "metadata", "started_at", "completed_at",
        }
        sets: List[str] = []
        params: List[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key == "steps":
                sets.append("steps_json = ?")
                params.append(_dumps(value))
            elif key == "metadata":
                sets.append("metadata_json = ?")
                params.append(_dumps(value))
            else:
                sets.append(f"{key} = ?")
                params.append(value)
        if not sets:
            return self.get_ghost_task(task_id)
        params.append(task_id)
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(f"UPDATE chat_ghost_tasks SET {', '.join(sets)} WHERE task_id = ?", params)
                conn.commit()
            finally:
                conn.close()
        return self.get_ghost_task(task_id)

    # ------------------------------------------------------------------
    # Simulations
    # ------------------------------------------------------------------

    def create_simulation(
        self,
        scenario: str,
        iterations: int,
        input_data: Dict[str, Any],
        result_data: Dict[str, Any],
        summary: str,
        conversation_id: Optional[int] = None,
        message_id: Optional[int] = None,
        created_by: str = "operator",
        status: str = "completed",
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """INSERT INTO chat_simulations
                       (conversation_id, scenario, iterations, status, input_json, result_json, summary,
                        message_id, created_by, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        conversation_id, scenario, int(iterations), status, _dumps(input_data),
                        _dumps(result_data), summary, message_id, created_by, now,
                    ),
                )
                sid = int(cur.lastrowid)
                conn.commit()
            finally:
                conn.close()
        return self.get_simulation(sid) or {}

    def get_simulation(self, simulation_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM chat_simulations WHERE simulation_id = ?", (simulation_id,)
            ).fetchone()
            return self._simulation(row)
        finally:
            conn.close()

    def list_simulations(self, conversation_id: Optional[int] = None, limit: int = 30) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            if conversation_id is None:
                rows = conn.execute(
                    "SELECT * FROM chat_simulations ORDER BY simulation_id DESC LIMIT ?", (int(limit),)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM chat_simulations WHERE conversation_id = ? ORDER BY simulation_id DESC LIMIT ?",
                    (conversation_id, int(limit)),
                ).fetchall()
            return [self._simulation(r) for r in rows]
        finally:
            conn.close()

    def link_simulation_message(self, simulation_id: int, message_id: int) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE chat_simulations SET message_id = ? WHERE simulation_id = ?",
                    (message_id, simulation_id),
                )
                conn.commit()
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    def stats(self) -> Dict[str, Any]:
        conn = self._connect()
        try:
            one = lambda sql, params=(): conn.execute(sql, params).fetchone()[0]  # noqa: E731
            total_messages = int(one("SELECT COUNT(*) FROM chat_messages"))
            user_messages = int(one("SELECT COUNT(*) FROM chat_messages WHERE role = 'user'"))
            assistant_messages = int(one("SELECT COUNT(*) FROM chat_messages WHERE role = 'assistant'"))
            return {
                "schema_version": self.schema_version,
                "conversations": int(one("SELECT COUNT(*) FROM chat_conversations")),
                "messages": total_messages,
                "user_messages": user_messages,
                "assistant_messages": assistant_messages,
                "attachments": int(one("SELECT COUNT(*) FROM chat_attachments")),
                "attachment_bytes": int(one("SELECT COALESCE(SUM(size_bytes), 0) FROM chat_attachments")),
                "runs": int(one("SELECT COUNT(*) FROM chat_runs")),
                "runs_active": int(one("SELECT COUNT(*) FROM chat_runs WHERE status IN ('pending','streaming')")),
                "runs_completed": int(one("SELECT COUNT(*) FROM chat_runs WHERE status = 'completed'")),
                "runs_aborted": int(one("SELECT COUNT(*) FROM chat_runs WHERE status = 'aborted'")),
                "runs_failed": int(one("SELECT COUNT(*) FROM chat_runs WHERE status = 'error'")),
                "ghost_tasks": int(one("SELECT COUNT(*) FROM chat_ghost_tasks")),
                "ghost_tasks_completed": int(one("SELECT COUNT(*) FROM chat_ghost_tasks WHERE status = 'completed'")),
                "simulations": int(one("SELECT COUNT(*) FROM chat_simulations")),
            }
        finally:
            conn.close()
