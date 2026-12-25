"""
DARCK NEURAL CORE — Persistent Shadow Memory Store (Phase 06)
Thread-safe SQLite store with additive migrations, lightweight FTS5 indexing,
explicit approval/quarantine enforcement, expiration settings, related memory
connections, importance ranking, history, export, and live backups.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .migrations import LATEST_SCHEMA_VERSION, MigrationManager
from .models import (
    Approval,
    MemoryConfig,
    MemoryHistoryEntry,
    MemoryItem,
    MemoryRelationship,
    PrivacyScreening,
    compute_content_hash,
    importance_label,
    is_expired,
    normalize_category,
    normalize_tags,
    parse_iso,
    tokenize,
    utc_now,
    utc_now_iso,
)
from .privacy import screen_fields

_UPDATABLE_FIELDS = {
    "title", "content", "category", "tags", "importance", "pinned",
    "retention_policy", "ttl_days", "expires_at", "scope", "project",
    "session_id", "source", "conversation_turn_count", "approval", "privacy",
    "quarantined", "access_count", "last_accessed_at",
}

_EXPORT_DISCLAIMER = (
    "Privacy policy: every memory requires explicit user approval; secrets are never stored; "
    "sensitive personal information is never stored silently and is visibly labeled when "
    "explicitly acknowledged. Unapproved or quarantined records are exported for inspection "
    "only and are excluded from DARCKCHAT GPT context retrieval."
)


class DuplicateMemoryError(ValueError):
    """Raised when an edit would collide with an existing memory content hash."""


class ShadowMemoryStore:
    """SQLite-backed persistent memory repository (lightweight, 4 GB RAM friendly)."""

    def __init__(
        self,
        db_path: Path | str,
        backup_dir: Optional[Path | str] = None,
        auto_backup_before_migration: bool = True,
        on_backup: Optional[Any] = None,
        on_migration: Optional[Any] = None,
    ) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._backup_dir = Path(backup_dir) if backup_dir is not None else self._db_path.parent / "backups"
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA busy_timeout = 5000")
        self.migration_manager = MigrationManager(
            db_path=self._db_path,
            backup_dir=self._backup_dir,
            auto_backup=auto_backup_before_migration,
            on_backup=on_backup,
            on_migration=on_migration,
        )
        self.migration_info = self.migration_manager.migrate(self._conn)
        self.fts_enabled = bool(self.migration_info["fts_enabled"])

    @property
    def db_path(self) -> Path:
        return self._db_path

    @property
    def backup_dir(self) -> Path:
        return self._backup_dir

    @property
    def schema_version(self) -> int:
        return LATEST_SCHEMA_VERSION

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _sync_fts(self, conn: sqlite3.Connection, memory_id: int, item: Optional[MemoryItem]) -> None:
        if not self.fts_enabled:
            return
        conn.execute("DELETE FROM sm_memory_fts WHERE memory_id = ?", (memory_id,))
        if item is None:
            return
        conn.execute(
            """
            INSERT INTO sm_memory_fts (memory_id, title, content, tags, project, category, scope)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                memory_id,
                item.title,
                item.content,
                " ".join(item.tags),
                item.project or "",
                item.category,
                item.scope,
            ),
        )

    def _set_tags(self, conn: sqlite3.Connection, memory_id: int, tags: Sequence[str]) -> None:
        conn.execute("DELETE FROM sm_memory_tags WHERE memory_id = ?", (memory_id,))
        for tag in normalize_tags(tags):
            conn.execute("INSERT OR IGNORE INTO sm_tags (tag) VALUES (?)", (tag,))
            conn.execute(
                "INSERT OR IGNORE INTO sm_memory_tags (memory_id, tag) VALUES (?, ?)",
                (memory_id, tag),
            )

    def _tags_for(self, conn: sqlite3.Connection, memory_id: int) -> List[str]:
        rows = conn.execute(
            "SELECT tag FROM sm_memory_tags WHERE memory_id = ? ORDER BY tag ASC", (memory_id,)
        ).fetchall()
        return [r["tag"] for r in rows]

    def _relationships_for(self, conn: sqlite3.Connection, memory_id: int) -> List[Dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT r.*,
                   CASE WHEN r.source_id = ? THEN t.title ELSE s.title END AS related_title,
                   CASE WHEN r.source_id = ? THEN 'outgoing' ELSE 'incoming' END AS direction
            FROM sm_relationships r
            JOIN sm_memory s ON s.id = r.source_id
            JOIN sm_memory t ON t.id = r.target_id
            WHERE r.source_id = ? OR r.target_id = ?
            ORDER BY r.relationship_id ASC
            """,
            (memory_id, memory_id, memory_id, memory_id),
        ).fetchall()
        return [dict(r) for r in rows]

    def _history_for(self, conn: sqlite3.Connection, memory_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM sm_history WHERE memory_id = ? ORDER BY history_id DESC LIMIT ?",
            (memory_id, max(1, min(limit, 200))),
        ).fetchall()
        return [self._history_row_to_dict(r) for r in rows]

    @staticmethod
    def _history_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        data = dict(row)
        try:
            data["snapshot"] = json.loads(data.pop("snapshot_json") or "{}")
        except json.JSONDecodeError:
            data["snapshot"] = {}
        return data

    def _add_history(
        self,
        conn: sqlite3.Connection,
        item: MemoryItem,
        action: str,
        actor: str = "user",
        message: str = "",
    ) -> None:
        conn.execute(
            """
            INSERT INTO sm_history (memory_id, action, revision, snapshot_json, actor, message, changed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item.memory_id,
                action,
                item.revision,
                json.dumps(item.to_snapshot(), ensure_ascii=False),
                actor or "user",
                message[:500],
                utc_now_iso(),
            ),
        )

    def _row_to_item(
        self,
        conn: sqlite3.Connection,
        row: sqlite3.Row,
        include_relations: bool = False,
        include_history: bool = False,
    ) -> MemoryItem:
        try:
            approval_raw = json.loads(row["approval_json"] or "{}")
        except json.JSONDecodeError:
            approval_raw = {}
        try:
            privacy_raw = json.loads(row["privacy_json"] or "{}")
        except json.JSONDecodeError:
            privacy_raw = {}
        item = MemoryItem(
            title=row["title"],
            content=row["content"],
            approval=Approval.from_dict(approval_raw),
            scope=row["scope"],
            project=row["project"],
            session_id=row["session_id"],
            category=row["category"],
            tags=self._tags_for(conn, row["id"]),
            importance=float(row["importance"]),
            pinned=bool(row["pinned"]),
            retention_policy=row["retention_policy"],
            ttl_days=row["ttl_days"],
            expires_at=row["expires_at"],
            source=row["source"],
            conversation_turn_count=row["conversation_turn_count"],
            privacy=PrivacyScreening.from_dict(privacy_raw),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_accessed_at=row["last_accessed_at"],
            access_count=int(row["access_count"]),
            revision=int(row["revision"]),
            quarantined=bool(row["quarantined"]),
            content_hash=row["content_hash"],
            memory_id=row["id"],
        )
        if include_relations:
            item.relationships = self._relationships_for(conn, row["id"])
        if include_history:
            item.history = self._history_for(conn, row["id"])
        return item

    @staticmethod
    def _fts_query(text: str) -> str:
        tokens = [t.replace('"', "") for t in re.findall(r"[^\W_]+", text, re.UNICODE) if t.strip()]
        return " AND ".join(f'"{t}"' for t in tokens[:12])

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def create_memory(self, item: MemoryItem) -> Tuple[MemoryItem, bool]:
        """Persist a new approved memory. Returns (stored_item, created)."""
        item.validate()
        if item.quarantined:
            raise ValueError("Cannot create a quarantined memory directly.")
        item.approval.validate()
        now = utc_now_iso()
        with self._lock, self._conn:
            existing = self._conn.execute(
                "SELECT * FROM sm_memory WHERE content_hash = ? ORDER BY id ASC LIMIT 1",
                (item.content_hash,),
            ).fetchone()
            if existing is not None:
                return self._row_to_item(self._conn, existing, include_relations=True), False

            cur = self._conn.execute(
                """
                INSERT INTO sm_memory (
                    title, content, category, importance, created_at, updated_at, content_hash,
                    approval_json, privacy_json, scope, project, session_id, pinned,
                    retention_policy, ttl_days, expires_at, source, conversation_turn_count,
                    access_count, last_accessed_at, revision, quarantined
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.title,
                    item.content,
                    item.category,
                    item.importance,
                    item.created_at or now,
                    item.updated_at or now,
                    item.content_hash,
                    json.dumps(item.approval.to_dict(), ensure_ascii=False),
                    json.dumps(item.privacy.to_dict(), ensure_ascii=False),
                    item.scope,
                    item.project,
                    item.session_id,
                    int(item.pinned),
                    item.retention_policy,
                    item.ttl_days,
                    item.expires_at,
                    item.source,
                    item.conversation_turn_count,
                    item.access_count,
                    item.last_accessed_at,
                    item.revision,
                    int(item.quarantined),
                ),
            )
            item.memory_id = int(cur.lastrowid)
            self._set_tags(self._conn, item.memory_id, item.tags)
            self._sync_fts(self._conn, item.memory_id, item)
            self._add_history(
                self._conn, item, action="created", actor=item.approval.approved_by,
                message="User-approved memory created after privacy screening.",
            )
            self._conn.commit()
        return self.get_memory(item.memory_id, include_relations=True) or item, True

    def get_memory(
        self,
        memory_id: int,
        include_relations: bool = True,
        include_history: bool = False,
    ) -> Optional[MemoryItem]:
        """Inspect any stored memory (including unapproved/quarantined/expired)."""
        with self._lock:
            row = self._conn.execute("SELECT * FROM sm_memory WHERE id = ?", (memory_id,)).fetchone()
            if row is None:
                return None
            return self._row_to_item(
                self._conn, row, include_relations=include_relations, include_history=include_history
            )

    def update_memory(
        self,
        memory_id: int,
        actor: str = "user",
        **changes: Any,
    ) -> Optional[MemoryItem]:
        unknown = set(changes) - _UPDATABLE_FIELDS
        if unknown:
            raise ValueError(f"Unsupported memory fields: {sorted(unknown)}")
        with self._lock, self._conn:
            row = self._conn.execute("SELECT * FROM sm_memory WHERE id = ?", (memory_id,)).fetchone()
            if row is None:
                return None
            current = self._row_to_item(self._conn, row)
            merged = MemoryItem(
                title=changes.get("title", current.title),
                content=changes.get("content", current.content),
                approval=Approval.from_dict(changes.get("approval", current.approval)),
                scope=changes.get("scope", current.scope),
                project=changes.get("project", current.project),
                session_id=changes.get("session_id", current.session_id),
                category=changes.get("category", current.category),
                tags=normalize_tags(changes.get("tags", current.tags)),
                importance=changes.get("importance", current.importance),
                pinned=changes.get("pinned", current.pinned),
                retention_policy=changes.get("retention_policy", current.retention_policy),
                ttl_days=changes.get("ttl_days", current.ttl_days),
                expires_at=changes.get("expires_at", current.expires_at),
                source=changes.get("source", current.source),
                conversation_turn_count=changes.get("conversation_turn_count", current.conversation_turn_count),
                privacy=PrivacyScreening.from_dict(changes.get("privacy", current.privacy)),
                created_at=current.created_at,
                updated_at=utc_now_iso(),
                last_accessed_at=current.last_accessed_at,
                access_count=current.access_count,
                revision=current.revision + 1,
                quarantined=changes.get("quarantined", current.quarantined),
                content_hash="",
                memory_id=memory_id,
            )
            merged.validate()

            collision = self._conn.execute(
                "SELECT id FROM sm_memory WHERE content_hash = ? AND id != ? LIMIT 1",
                (merged.content_hash, memory_id),
            ).fetchone()
            if collision is not None:
                raise DuplicateMemoryError(f"Content matches existing memory #{collision['id']}.")

            self._conn.execute(
                """
                UPDATE sm_memory SET
                    title = ?, content = ?, category = ?, importance = ?, updated_at = ?,
                    content_hash = ?, approval_json = ?, privacy_json = ?, scope = ?,
                    project = ?, session_id = ?, pinned = ?, retention_policy = ?,
                    ttl_days = ?, expires_at = ?, source = ?, conversation_turn_count = ?,
                    access_count = ?, last_accessed_at = ?, revision = ?, quarantined = ?
                WHERE id = ?
                """,
                (
                    merged.title,
                    merged.content,
                    merged.category,
                    merged.importance,
                    merged.updated_at,
                    merged.content_hash,
                    json.dumps(merged.approval.to_dict(), ensure_ascii=False),
                    json.dumps(merged.privacy.to_dict(), ensure_ascii=False),
                    merged.scope,
                    merged.project,
                    merged.session_id,
                    int(merged.pinned),
                    merged.retention_policy,
                    merged.ttl_days,
                    merged.expires_at,
                    merged.source,
                    merged.conversation_turn_count,
                    merged.access_count,
                    merged.last_accessed_at,
                    merged.revision,
                    int(merged.quarantined),
                    memory_id,
                ),
            )
            self._set_tags(self._conn, memory_id, merged.tags)
            self._sync_fts(self._conn, memory_id, merged)
            changed = sorted(k for k in changes)
            self._add_history(
                self._conn, current, action="superseded_by_update", actor=actor,
                message=f"Previous revision before edit of fields: {', '.join(changed)}",
            )
            self._add_history(
                self._conn, merged, action="updated", actor=actor,
                message=f"Updated fields: {', '.join(changed)}",
            )
            self._conn.commit()
        return self.get_memory(memory_id) or merged

    def delete_memory(self, memory_id: int, actor: str = "user") -> bool:
        """Delete a memory while preserving its full history snapshot."""
        with self._lock, self._conn:
            row = self._conn.execute("SELECT * FROM sm_memory WHERE id = ?", (memory_id,)).fetchone()
            if row is None:
                return False
            item = self._row_to_item(self._conn, row)
            self._add_history(self._conn, item, action="deleted", actor=actor, message="Memory deleted.")
            self._sync_fts(self._conn, memory_id, None)
            self._conn.execute("DELETE FROM sm_memory WHERE id = ?", (memory_id,))
            self._conn.commit()
        return True

    def record_access(self, memory_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE sm_memory SET access_count = access_count + 1, last_accessed_at = ? WHERE id = ?",
                (utc_now_iso(), memory_id),
            )
            self._conn.commit()

    # ------------------------------------------------------------------
    # Listing, filtering, search & contextual retrieval
    # ------------------------------------------------------------------

    @staticmethod
    def is_retrievable(item: MemoryItem, include_expired: bool = False) -> bool:
        """Strict gate: approved, not quarantined, privacy-clean (or acknowledged PII)."""
        if not item.approval.approved or item.quarantined:
            return False
        if item.privacy.secrets_detected:
            return False
        if item.privacy.sensitive_pii_detected and not item.privacy.pii_explicitly_allowed:
            return False
        if not include_expired and item.expired:
            return False
        return True

    def _post_filter(
        self,
        items: List[MemoryItem],
        scope: Optional[str] = None,
        category: Optional[str] = None,
        project: Optional[str] = None,
        session_id: Optional[str] = None,
        tag: Optional[str] = None,
        min_importance: Optional[float] = None,
        only_retrievable: bool = False,
        include_expired: bool = True,
    ) -> List[MemoryItem]:
        out = items
        if scope and scope.lower() != "all":
            out = [i for i in out if i.scope == scope.lower()]
        if category and category.lower() != "all":
            cat = normalize_category(category)
            out = [i for i in out if i.category == cat]
        if project and project.lower() != "all":
            out = [i for i in out if (i.project or "").lower() == project.lower()]
        if session_id:
            out = [i for i in out if i.session_id == session_id]
        if tag and tag.lower() != "all":
            tags = normalize_tags([tag])
            if tags:
                out = [i for i in out if tags[0] in i.tags]
        if min_importance is not None:
            out = [i for i in out if i.effective_importance >= float(min_importance)]
        if only_retrievable:
            out = [i for i in out if self.is_retrievable(i, include_expired=False)]
        return out

    def _all_rows(self, conn: sqlite3.Connection) -> List[MemoryItem]:
        rows = conn.execute("SELECT * FROM sm_memory ORDER BY id ASC").fetchall()
        return [self._row_to_item(conn, r) for r in rows]

    def _search_rows(self, conn: sqlite3.Connection, query: str, limit: int) -> Tuple[List[MemoryItem], str]:
        q = query.strip()
        if not q:
            return [], "none"
        if self.fts_enabled:
            fts_query = self._fts_query(q)
            if fts_query:
                try:
                    rows = conn.execute(
                        """
                        SELECT m.* FROM sm_memory m
                        JOIN sm_memory_fts f ON CAST(f.memory_id AS INTEGER) = m.id
                        WHERE sm_memory_fts MATCH ?
                        ORDER BY rank, m.id DESC
                        LIMIT ?
                        """,
                        (fts_query, limit),
                    ).fetchall()
                    return [self._row_to_item(conn, r) for r in rows], "fts5"
                except sqlite3.OperationalError:
                    pass
        like_q = f"%{q.lower()}%"
        rows = conn.execute(
            """
            SELECT m.* FROM sm_memory m
            WHERE LOWER(m.title) LIKE ? OR LOWER(m.content) LIKE ? OR LOWER(m.project) LIKE ?
               OR LOWER(m.category) LIKE ?
               OR EXISTS (SELECT 1 FROM sm_memory_tags t WHERE t.memory_id = m.id AND t.tag LIKE ?)
            ORDER BY m.updated_at DESC, m.id DESC
            LIMIT ?
            """,
            (like_q, like_q, like_q, like_q, like_q, limit),
        ).fetchall()
        return [self._row_to_item(conn, r) for r in rows], "like"

    def list_memories(
        self,
        scope: Optional[str] = None,
        category: Optional[str] = None,
        project: Optional[str] = None,
        session_id: Optional[str] = None,
        tag: Optional[str] = None,
        min_importance: Optional[float] = None,
        only_retrievable: bool = False,
        include_expired: Optional[bool] = None,
        search: Optional[str] = None,
        limit: int = 120,
        offset: int = 0,
    ) -> List[MemoryItem]:
        """Inspect stored memories. Defaults to showing ALL records for transparent audit."""
        if include_expired is None:
            include_expired = not only_retrievable
        safe_limit = max(1, min(int(limit), 300))
        safe_offset = max(0, int(offset))
        with self._lock:
            if search and search.strip():
                items, _ = self._search_rows(self._conn, search, safe_limit * 4 + safe_offset)
            else:
                items = self._all_rows(self._conn)
                items.sort(key=lambda i: (i.effective_importance, i.updated_at, i.memory_id or 0), reverse=True)
        items = self._post_filter(
            items, scope=scope, category=category, project=project, session_id=session_id,
            tag=tag, min_importance=min_importance, only_retrievable=only_retrievable,
            include_expired=include_expired,
        )
        return items[safe_offset:safe_offset + safe_limit]

    def search_memories(
        self,
        query: str,
        only_retrievable: bool = True,
        include_expired: bool = False,
        limit: int = 50,
        **filters: Any,
    ) -> Tuple[List[MemoryItem], str]:
        with self._lock:
            items, mode = self._search_rows(self._conn, query, max(50, min(int(limit) * 4, 400)))
        items = self._post_filter(
            items, only_retrievable=only_retrievable, include_expired=include_expired, **filters
        )
        return items[:max(1, min(int(limit), 100))], mode

    @staticmethod
    def _lexical_score(item: MemoryItem, query_tokens: set[str]) -> Tuple[float, str]:
        if not query_tokens:
            return 0.0, "context"
        title_hits = len(query_tokens & tokenize(item.title))
        tag_hits = len(query_tokens & tokenize(" ".join(item.tags)))
        project_hits = len(query_tokens & tokenize(item.project or ""))
        content_hits = len(query_tokens & tokenize(item.content))
        weighted = title_hits * 0.45 + tag_hits * 0.20 + project_hits * 0.20 + content_hits * 0.15
        coverage = min(1.0, weighted / max(1.0, len(query_tokens) * 0.6))
        if title_hits or tag_hits or project_hits or content_hits:
            reason = "lexical_match"
        else:
            reason = "importance_context"
        return round(min(1.0, coverage), 4), reason

    @staticmethod
    def _recency_score(item: MemoryItem, now: datetime) -> float:
        created = parse_iso(item.created_at) or now
        age_days = max(0.0, (now - created).total_seconds() / 86400.0)
        return round(max(0.0, 1.0 - age_days / 365.0), 4)

    def retrieve_context(
        self,
        query: str = "",
        scope: Optional[str] = None,
        project: Optional[str] = None,
        session_id: Optional[str] = None,
        category: Optional[str] = None,
        tag: Optional[str] = None,
        min_importance: Optional[float] = None,
        include_expired: bool = False,
        limit: int = 8,
        include_related: bool = True,
        related_limit: int = 3,
        record_access: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Rank and return relevant, safe memories for DARCKCHAT GPT.
        Unapproved, quarantined, expired, secret-bearing, or unacknowledged-PII
        memories are strictly excluded.
        """
        safe_limit = max(1, min(int(limit), 30))
        query_tokens = tokenize(query or "")
        with self._lock:
            candidates, _ = self._search_rows(self._conn, query, 200) if query.strip() else (self._all_rows(self._conn), "all")
        candidates = self._post_filter(
            candidates, scope=scope, category=category, project=project, session_id=session_id,
            tag=tag, min_importance=min_importance, only_retrievable=True,
            include_expired=include_expired,
        )
        now = utc_now()
        scored: Dict[int, Dict[str, Any]] = {}
        for item in candidates:
            if item.memory_id is None:
                continue
            lex, reason = self._lexical_score(item, query_tokens)
            imp = item.effective_importance
            rec = self._recency_score(item, now)
            score = round(min(1.0, 0.55 * lex + 0.30 * imp + 0.15 * rec), 4)
            if scope and item.scope == scope:
                score = round(min(1.0, score + 0.02), 4)
            if project and item.project and item.project.lower() == project.lower():
                score = round(min(1.0, score + 0.05), 4)
            scored[item.memory_id] = {"item": item, "score": score, "reason": reason}

        seeds = sorted(scored.values(), key=lambda x: (x["score"], x["item"].memory_id or 0), reverse=True)[:safe_limit]
        selected = list(seeds)

        if include_related and related_limit > 0 and seeds:
            seed_ids = {s["item"].memory_id for s in seeds}
            extra: List[Dict[str, Any]] = []
            with self._lock:
                for seed in seeds[:min(4, len(seeds))]:
                    for rel in self.find_related(seed["item"].memory_id, limit=related_limit, min_similarity=0.18):
                        rid = rel["memory"]["id"]
                        if rid in seed_ids or rid not in scored:
                            continue
                        rel_item = scored[rid]["item"]
                        if not self.is_retrievable(rel_item, include_expired=include_expired):
                            continue
                        seed_ids.add(rid)
                        extra.append({
                            "item": rel_item,
                            "score": round(scored[rid]["score"] * 0.75, 4),
                            "reason": f"related_to:#{seed['item'].memory_id} ({rel['connection_type']})",
                        })
            selected.extend(extra[:max(0, related_limit * 2)])

        selected.sort(key=lambda x: (x["score"], x["item"].memory_id or 0), reverse=True)
        result = selected[:safe_limit + (related_limit * 2 if include_related else 0)]
        if record_access:
            with self._lock, self._conn:
                for entry in result:
                    self.record_access(entry["item"].memory_id)
                self._conn.commit()
        return [
            {
                "memory": entry["item"].to_dict(include_relations=False),
                "relevance_score": entry["score"],
                "retrieval_reason": entry["reason"],
            }
            for entry in result
        ]

    def find_duplicates(
        self,
        title: Optional[str] = None,
        content: Optional[str] = None,
        memory_id: Optional[int] = None,
        min_similarity: float = 0.85,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            if memory_id is not None and not (title and content):
                subject = self._conn.execute("SELECT title, content FROM sm_memory WHERE id = ?", (memory_id,)).fetchone()
                if subject is not None:
                    title = title or subject["title"]
                    content = content or subject["content"]
            cand_tokens = tokenize(f"{title or ''} {content or ''}")
            cand_hash = compute_content_hash(title or "", content or "")
            rows = self._conn.execute("SELECT * FROM sm_memory").fetchall()
            matches: List[Dict[str, Any]] = []
            for row in rows:
                if memory_id is not None and row["id"] == memory_id:
                    continue
                if cand_hash and row["content_hash"] == cand_hash:
                    matches.append({
                        "memory_id": row["id"], "title": row["title"],
                        "match_type": "exact", "similarity": 1.0,
                    })
                    continue
                if not cand_tokens:
                    continue
                a, b = cand_tokens, tokenize(f"{row['title']} {row['content']}")
                score = len(a & b) / len(a | b) if (a | b) else 0.0
                if score >= min_similarity:
                    matches.append({
                        "memory_id": row["id"], "title": row["title"],
                        "match_type": "similar", "similarity": round(score, 4),
                    })
        matches.sort(key=lambda m: (m["similarity"], m["memory_id"]), reverse=True)
        return matches[:20]

    # ------------------------------------------------------------------
    # Related memory connections
    # ------------------------------------------------------------------

    def add_relationship(
        self,
        source_id: int,
        target_id: int,
        relation_type: str,
        note: str = "",
    ) -> Dict[str, Any]:
        rel = MemoryRelationship(int(source_id), int(target_id), str(relation_type), str(note))
        rel.validate()
        with self._lock, self._conn:
            for mid in (rel.source_id, rel.target_id):
                if self._conn.execute("SELECT 1 FROM sm_memory WHERE id = ?", (mid,)).fetchone() is None:
                    raise ValueError(f"Memory #{mid} does not exist.")
            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO sm_relationships (source_id, target_id, relation_type, note, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (rel.source_id, rel.target_id, rel.relation_type, rel.note, rel.created_at),
            )
            self._conn.commit()
            rel.relationship_id = int(cur.lastrowid) if cur.rowcount else None
            if rel.relationship_id is None:
                row = self._conn.execute(
                    """
                    SELECT * FROM sm_relationships
                    WHERE source_id = ? AND target_id = ? AND relation_type = ?
                    """,
                    (rel.source_id, rel.target_id, rel.relation_type),
                ).fetchone()
                return dict(row) if row else rel.to_dict()
            return rel.to_dict()

    def delete_relationship(self, memory_id: int, relationship_id: int) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "DELETE FROM sm_relationships WHERE relationship_id = ? AND (source_id = ? OR target_id = ?)",
                (relationship_id, memory_id, memory_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def list_relationships(self, memory_id: int) -> List[Dict[str, Any]]:
        with self._lock:
            return self._relationships_for(self._conn, memory_id)

    def find_related(
        self,
        memory_id: int,
        limit: int = 6,
        min_similarity: float = 0.12,
        only_retrievable: bool = True,
    ) -> List[Dict[str, Any]]:
        """Explicit relationships first, then lightweight token/tag/project similarity."""
        with self._lock:
            subject = self.get_memory(memory_id, include_relations=False)
            if subject is None:
                return []
            rows = self._conn.execute("SELECT * FROM sm_memory WHERE id != ?", (memory_id,)).fetchall()
            others = [self._row_to_item(self._conn, r) for r in rows]
            explicit_by_id = {
                (r["target_id"] if r["source_id"] == memory_id else r["source_id"]): r
                for r in self._relationships_for(self._conn, memory_id)
            }

        subj_tokens = tokenize(f"{subject.title} {subject.content}")
        results: Dict[int, Dict[str, Any]] = {}
        for other in others:
            if other.memory_id is None:
                continue
            if only_retrievable and not self.is_retrievable(other):
                continue
            if other.memory_id in explicit_by_id:
                rel = explicit_by_id[other.memory_id]
                results[other.memory_id] = {
                    "memory": other.to_dict(include_relations=False),
                    "connection_type": "explicit:" + rel["relation_type"],
                    "similarity": 1.0,
                    "relationship_id": rel["relationship_id"],
                }
                continue
            o_tokens = tokenize(f"{other.title} {other.content}")
            token_sim = len(subj_tokens & o_tokens) / len(subj_tokens | o_tokens) if (subj_tokens | o_tokens) else 0.0
            shared_tags = len(set(subject.tags) & set(other.tags))
            shared_project = 0.15 if (subject.project and subject.project == other.project) else 0.0
            shared_category = 0.05 if subject.category == other.category else 0.0
            score = round(min(1.0, 0.65 * token_sim + 0.12 * min(shared_tags, 4) + shared_project + shared_category), 4)
            if score >= min_similarity:
                results[other.memory_id] = {
                    "memory": other.to_dict(include_relations=False),
                    "connection_type": "semantic_similarity",
                    "similarity": score,
                    "relationship_id": None,
                }
        out = sorted(results.values(), key=lambda x: (x["similarity"], x["memory"]["id"]), reverse=True)
        return out[:max(1, min(limit, 25))]

    # ------------------------------------------------------------------
    # History, aggregates, privacy audit, export & backup
    # ------------------------------------------------------------------

    def list_history(self, memory_id: Optional[int] = None, limit: int = 50) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with self._lock:
            if memory_id is not None:
                return self._history_for(self._conn, memory_id, limit=safe_limit)
            rows = self._conn.execute("SELECT * FROM sm_history ORDER BY history_id DESC LIMIT ?", (safe_limit,)).fetchall()
            return [self._history_row_to_dict(r) for r in rows]

    def categories(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT category, COUNT(*) AS count FROM sm_memory GROUP BY category ORDER BY count DESC, category ASC"
            ).fetchall()
        return [{"category": r["category"], "count": r["count"]} for r in rows]

    def projects(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT project, COUNT(*) AS count FROM sm_memory WHERE project IS NOT NULL AND project != '' GROUP BY project ORDER BY count DESC, project ASC"
            ).fetchall()
        return [{"project": r["project"], "count": r["count"]} for r in rows]

    def tags(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT t.tag, COUNT(*) AS count FROM sm_memory_tags t GROUP BY t.tag ORDER BY count DESC, t.tag ASC"
            ).fetchall()
        return [{"tag": r["tag"], "count": r["count"]} for r in rows]

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            items = self._all_rows(self._conn)
            rel_count = self._conn.execute("SELECT COUNT(*) FROM sm_relationships").fetchone()[0]
            hist_count = self._conn.execute("SELECT COUNT(*) FROM sm_history").fetchone()[0]
            tags_count = self._conn.execute("SELECT COUNT(*) FROM sm_tags").fetchone()[0]
            applied = self._conn.execute("SELECT version FROM sm_schema_migrations ORDER BY version").fetchall()
        approved = [i for i in items if i.approval.approved and not i.quarantined]
        expired = [i for i in items if i.expired]
        quarantined = [i for i in items if i.quarantined or not i.approval.approved]
        by_scope: Dict[str, int] = {}
        by_category: Dict[str, int] = {}
        for i in items:
            by_scope[i.scope] = by_scope.get(i.scope, 0) + 1
            by_category[i.category] = by_category.get(i.category, 0) + 1
        backups = list(self._backup_dir.glob("memory_*.db")) if self._backup_dir.exists() else []
        return {
            "total_items": len(items),
            "approved_items": len(approved),
            "retrievable_items": sum(1 for i in items if self.is_retrievable(i)),
            "quarantined_items": len(quarantined),
            "expired_items": len(expired),
            "pinned_items": sum(1 for i in items if i.pinned),
            "pii_acknowledged_items": sum(1 for i in items if i.privacy.sensitive_pii_detected and i.privacy.pii_explicitly_allowed),
            "by_scope": by_scope,
            "by_category": by_category,
            "relationships_count": rel_count,
            "history_entries": hist_count,
            "tags_count": tags_count,
            "fts_enabled": self.fts_enabled,
            "schema_version": self.schema_version,
            "migrations_applied": [int(r["version"]) for r in applied],
            "backup_count": len(backups),
            "db_path": str(self._db_path),
            "db_size_bytes": self._db_path.stat().st_size if self._db_path.exists() else 0,
        }

    def privacy_audit(self) -> Dict[str, Any]:
        """Inspect every stored memory for secret/PII exposure without leaking values."""
        with self._lock:
            items = self._all_rows(self._conn)
        flagged: List[Dict[str, Any]] = []
        secret_count = 0
        pii_count = 0
        for item in items:
            fields = {
                "title": item.title,
                "content": item.content,
                "project": item.project or "",
                "session_id": item.session_id or "",
            }
            screen = screen_fields(fields)
            if screen.has_secrets:
                secret_count += 1
            if screen.has_pii:
                pii_count += 1
            if screen.has_secrets or screen.has_pii or item.quarantined or not item.approval.approved:
                flagged.append({
                    "memory_id": item.memory_id,
                    "title": item.title,
                    "approved": item.approval.approved,
                    "quarantined": item.quarantined,
                    "retrievable": self.is_retrievable(item),
                    "screening": screen.to_dict(),
                })
        return {
            "ok": True,
            "scanned": len(items),
            "records_with_secrets": secret_count,
            "records_with_pii": pii_count,
            "unapproved_or_quarantined": sum(1 for i in items if i.quarantined or not i.approval.approved),
            "policy": "Secrets are never accepted; flagged legacy/unapproved records are excluded from retrieval.",
            "flagged": flagged,
        }

    def export_data(self, include_history: bool = True) -> Dict[str, Any]:
        with self._lock:
            items = self._all_rows(self._conn)
            full = [
                self._row_to_item(
                    self._conn,
                    self._conn.execute("SELECT * FROM sm_memory WHERE id = ?", (i.memory_id,)).fetchone(),
                    include_relations=True,
                    include_history=include_history,
                ).to_dict(include_relations=True, include_history=include_history)
                for i in items
            ]
            rels = self._conn.execute("SELECT * FROM sm_relationships ORDER BY relationship_id ASC").fetchall()
        return {
            "format": "darck_shadow_memory_export",
            "format_version": 1,
            "exported_at": utc_now_iso(),
            "schema_version": self.schema_version,
            "fts_enabled": self.fts_enabled,
            "disclaimer": _EXPORT_DISCLAIMER,
            "stats": self.stats(),
            "items": full,
            "relationships": [dict(r) for r in rels],
            "history": self.list_history(limit=200) if include_history else [],
        }

    def export_markdown(self) -> str:
        items = self.list_memories(limit=300)
        lines = [
            "# DARCK NEURAL CORE — Shadow Memory Export",
            "",
            f"Exported: {utc_now_iso()} · Schema v{self.schema_version} · FTS5: {'ON' if self.fts_enabled else 'OFF'}",
            "",
            f"> {_EXPORT_DISCLAIMER}",
            "",
        ]
        for i in items:
            label = "APPROVED" if self.is_retrievable(i) else "EXCLUDED FROM RETRIEVAL"
            lines.extend([
                f"## [SM-{i.memory_id} · {i.scope.upper()} · {label}] {i.title}",
                "",
                f"- **Category:** {i.category} · **Tags:** {', '.join(i.tags) if i.tags else 'none'}",
                f"- **Project:** {i.project or '—'} · **Session:** {i.session_id or '—'}",
                f"- **Importance:** {i.importance:.2f} ({importance_label(i.effective_importance)}) · **Pinned:** {'yes' if i.pinned else 'no'}",
                f"- **Retention:** {i.retention_policy} · **Expires:** {i.expires_at or 'never'} · **Expired:** {'yes' if i.expired else 'no'}",
                f"- **Approval:** {i.approval.approved_by or 'NONE'} @ {i.approval.approved_at} (approved={i.approval.approved})",
                f"- **Quarantined:** {'yes' if i.quarantined else 'no'} · **Sensitive PII:** "
                + ("yes (explicitly acknowledged)" if i.privacy.sensitive_pii_detected else "no")
                + (" · **Secrets detected:** yes" if i.privacy.secrets_detected else ""),
                f"- **Updated:** {i.updated_at} · **Revision:** {i.revision} · **Recall count:** {i.access_count}",
                "",
                i.content,
                "",
            ])
        return "\n".join(lines)

    def backup(self, target_path: Optional[Path | str] = None) -> Path:
        self._backup_dir.mkdir(parents=True, exist_ok=True)
        if target_path is not None:
            target = Path(target_path)
            target.parent.mkdir(parents=True, exist_ok=True)
        else:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            target = self._backup_dir / f"memory_backup_{stamp}.db"
        with self._lock:
            dest = sqlite3.connect(str(target))
            try:
                self._conn.backup(dest)
            finally:
                dest.close()
        return target

    def close(self) -> None:
        with self._lock:
            self._conn.close()
