"""
DARCK NEURAL CORE — Persistent Knowledge Vault Store (Phase 05)
Thread-safe SQLite store with additive migrations, FTS5 full-text search (LIKE fallback),
categories/tags, source references, typed relationships, duplicate detection,
confidence & verification tracking, full history, export, and live backups.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .migrations import LATEST_SCHEMA_VERSION, MigrationManager
from .models import (
    CONFIRMED_CONFIDENCE_THRESHOLD,
    DEFAULT_CONFIDENCE,
    DEFAULT_CATEGORIES,
    VALID_VERIFICATION_STATUSES,
    KnowledgeHistoryEntry,
    KnowledgeItem,
    KnowledgeRelationship,
    Provenance,
    SourceReference,
    compute_content_hash,
    confidence_label,
    is_confirmed_fact,
    jaccard_similarity,
    normalize_category,
    normalize_tags,
    tokenize,
    utc_now_iso,
    verification_warning,
)

_UPDATABLE_FIELDS = {
    "title",
    "content",
    "summary",
    "category",
    "tags",
    "confidence",
    "verification_status",
    "verified_at",
    "verified_by",
    "verification_note",
    "provenance",
    "created_by",
    "sources",
}

_EXPORT_DISCLAIMER = (
    "Epistemic safety: only records with verification_status='verified' and "
    "confidence >= 0.70 are marked is_confirmed_fact=true. All other entries "
    "are unverified or pending and must not be presented as confirmed facts."
)


class DuplicateKnowledgeError(ValueError):
    """Raised when a create/update would collide with an existing content hash."""


class KnowledgeVaultStore:
    """SQLite-backed persistent knowledge repository."""

    def __init__(
        self,
        db_path: Path | str,
        backup_dir: Optional[Path | str] = None,
        auto_backup_before_migration: bool = True,
        duplicate_similarity_threshold: float = 0.85,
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
        self.duplicate_similarity_threshold = duplicate_similarity_threshold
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

    def _sync_fts(self, conn: sqlite3.Connection, item_id: int, item: Optional[KnowledgeItem]) -> None:
        if not self.fts_enabled:
            return
        conn.execute("DELETE FROM kv_knowledge_fts WHERE knowledge_id = ?", (item_id,))
        if item is None:
            return
        tags = " ".join(item.tags)
        conn.execute(
            """
            INSERT INTO kv_knowledge_fts (knowledge_id, title, summary, content, tags, category)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (item_id, item.title, item.summary, item.content, tags, item.category),
        )

    def _set_tags(self, conn: sqlite3.Connection, item_id: int, tags: Sequence[str]) -> None:
        conn.execute("DELETE FROM kv_knowledge_tags WHERE knowledge_id = ?", (item_id,))
        for tag in normalize_tags(tags):
            conn.execute("INSERT OR IGNORE INTO kv_tags (tag) VALUES (?)", (tag,))
            conn.execute(
                "INSERT OR IGNORE INTO kv_knowledge_tags (knowledge_id, tag) VALUES (?, ?)",
                (item_id, tag),
            )

    def _tags_for(self, conn: sqlite3.Connection, item_id: int) -> List[str]:
        rows = conn.execute(
            "SELECT tag FROM kv_knowledge_tags WHERE knowledge_id = ? ORDER BY tag ASC", (item_id,)
        ).fetchall()
        return [r["tag"] for r in rows]

    def _sources_for(self, conn: sqlite3.Connection, item_id: int) -> List[SourceReference]:
        rows = conn.execute(
            "SELECT * FROM kv_sources WHERE knowledge_id = ? ORDER BY source_id ASC", (item_id,)
        ).fetchall()
        return [
            SourceReference(
                source_id=r["source_id"],
                knowledge_id=r["knowledge_id"],
                title=r["title"],
                url=r["url"],
                citation=r["citation"],
                locator=r["locator"],
                retrieved_at=r["retrieved_at"],
            )
            for r in rows
        ]

    def _replace_sources(self, conn: sqlite3.Connection, item_id: int, sources: Sequence[SourceReference | Dict[str, Any]]) -> None:
        conn.execute("DELETE FROM kv_sources WHERE knowledge_id = ?", (item_id,))
        for raw in sources:
            src = SourceReference.from_dict(raw) if isinstance(raw, dict) else raw
            conn.execute(
                """
                INSERT INTO kv_sources (knowledge_id, title, url, citation, locator, retrieved_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item_id, src.title, src.url, src.citation, src.locator, src.retrieved_at),
            )

    def _relationships_for(self, conn: sqlite3.Connection, item_id: int) -> List[Dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT r.*,
                   CASE WHEN r.source_id = ? THEN t.title ELSE s.title END AS related_title,
                   CASE WHEN r.source_id = ? THEN 'outgoing' ELSE 'incoming' END AS direction
            FROM kv_relationships r
            JOIN kv_knowledge s ON s.id = r.source_id
            JOIN kv_knowledge t ON t.id = r.target_id
            WHERE r.source_id = ? OR r.target_id = ?
            ORDER BY r.relationship_id ASC
            """,
            (item_id, item_id, item_id, item_id),
        ).fetchall()
        return [dict(r) for r in rows]

    def _history_for(self, conn: sqlite3.Connection, item_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM kv_history WHERE knowledge_id = ? ORDER BY history_id DESC LIMIT ?",
            (item_id, max(1, min(limit, 200))),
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
        item: KnowledgeItem,
        action: str,
        actor: str = "operator",
        message: str = "",
    ) -> None:
        conn.execute(
            """
            INSERT INTO kv_history (knowledge_id, action, revision, snapshot_json, actor, message, changed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item.item_id,
                action,
                item.revision,
                json.dumps(item.to_snapshot(), ensure_ascii=False),
                actor or "operator",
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
    ) -> KnowledgeItem:
        try:
            provenance_raw = json.loads(row["provenance_json"] or "{}")
        except json.JSONDecodeError:
            provenance_raw = {}
        provenance = Provenance.from_dict(provenance_raw)
        if not provenance.origin_ref:
            provenance.origin_ref = f"legacy:v1:id:{row['id']}"
            provenance.origin_type = "import"
            provenance.method = "schema_v2_backfill"
        item = KnowledgeItem(
            title=row["title"],
            content=row["content"],
            provenance=provenance,
            summary=row["summary"],
            category=row["category"],
            tags=self._tags_for(conn, row["id"]),
            confidence=float(row["confidence"]),
            verification_status=row["verification_status"],
            verified_at=row["verified_at"],
            verified_by=row["verified_by"],
            verification_note=row["verification_note"],
            created_by=row["created_by"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            revision=int(row["revision"]),
            content_hash=row["content_hash"],
            item_id=row["id"],
            sources=self._sources_for(conn, row["id"]),
        )
        if include_relations:
            item.relationships = self._relationships_for(conn, row["id"])
        if include_history:
            item.history = self._history_for(conn, row["id"])
        return item

    def _fts_query(self, text: str) -> str:
        """Build a safe AND-joined FTS5 query from user terms (no raw FTS operators)."""
        import re

        tokens = [t.replace('"', "") for t in re.findall(r"[^\W_]+", text, re.UNICODE) if t.strip()]
        return " AND ".join(f'"{t}"' for t in tokens[:12])

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def create_item(
        self,
        item: KnowledgeItem,
        sources: Optional[Sequence[SourceReference | Dict[str, Any]]] = None,
    ) -> Tuple[KnowledgeItem, bool]:
        """Persist a new knowledge item. Returns (stored_item, created)."""
        item.validate()
        if sources:
            item.sources = [SourceReference.from_dict(s) if isinstance(s, dict) else s for s in sources]
        now = utc_now_iso()
        with self._lock, self._conn:
            existing = self._conn.execute(
                "SELECT * FROM kv_knowledge WHERE content_hash = ? ORDER BY id ASC LIMIT 1",
                (item.content_hash,),
            ).fetchone()
            if existing is not None:
                return self._row_to_item(self._conn, existing, include_relations=True), False

            cur = self._conn.execute(
                """
                INSERT INTO kv_knowledge (
                    title, content, summary, category, content_hash, created_by, created_at, updated_at,
                    provenance_json, confidence, verification_status, verified_at, verified_by,
                    verification_note, revision
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.title,
                    item.content,
                    item.summary,
                    item.category,
                    item.content_hash,
                    item.created_by,
                    item.created_at or now,
                    item.updated_at or now,
                    json.dumps(item.provenance.to_dict(), ensure_ascii=False),
                    item.confidence,
                    item.verification_status,
                    item.verified_at,
                    item.verified_by,
                    item.verification_note,
                    item.revision,
                ),
            )
            item.item_id = int(cur.lastrowid)
            self._set_tags(self._conn, item.item_id, item.tags)
            if item.sources:
                self._replace_sources(self._conn, item.item_id, item.sources)
            self._sync_fts(self._conn, item.item_id, item)
            self._add_history(self._conn, item, action="created", actor=item.created_by, message="Knowledge item created.")
            self._conn.commit()
        return self.get_item(item.item_id) or item, True

    def get_item(
        self,
        item_id: int,
        include_relations: bool = True,
        include_history: bool = False,
    ) -> Optional[KnowledgeItem]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM kv_knowledge WHERE id = ?", (item_id,)).fetchone()
            if row is None:
                return None
            return self._row_to_item(
                self._conn, row, include_relations=include_relations, include_history=include_history
            )

    def update_item(
        self,
        item_id: int,
        actor: str = "operator",
        **changes: Any,
    ) -> Optional[KnowledgeItem]:
        """Apply additive/mutable changes, bump revision, and snapshot previous state to history."""
        unknown = set(changes) - _UPDATABLE_FIELDS
        if unknown:
            raise ValueError(f"Unsupported knowledge fields: {sorted(unknown)}")
        with self._lock, self._conn:
            row = self._conn.execute("SELECT * FROM kv_knowledge WHERE id = ?", (item_id,)).fetchone()
            if row is None:
                return None
            current = self._row_to_item(self._conn, row, include_relations=False, include_history=False)
            merged = KnowledgeItem(
                title=changes.get("title", current.title),
                content=changes.get("content", current.content),
                provenance=Provenance.from_dict(changes.get("provenance", current.provenance)),
                summary=changes.get("summary", current.summary),
                category=changes.get("category", current.category),
                tags=normalize_tags(changes.get("tags", current.tags)),
                confidence=changes.get("confidence", current.confidence),
                verification_status=changes.get("verification_status", current.verification_status),
                verified_at=changes.get("verified_at", current.verified_at),
                verified_by=changes.get("verified_by", current.verified_by),
                verification_note=changes.get("verification_note", current.verification_note),
                created_by=changes.get("created_by", current.created_by),
                created_at=current.created_at,
                updated_at=utc_now_iso(),
                revision=current.revision + 1,
                content_hash="",
                item_id=item_id,
                sources=current.sources,
            )
            merged.validate()

            collision = self._conn.execute(
                "SELECT id FROM kv_knowledge WHERE content_hash = ? AND id != ? LIMIT 1",
                (merged.content_hash, item_id),
            ).fetchone()
            if collision is not None:
                raise DuplicateKnowledgeError(
                    f"Content matches existing knowledge item #{collision['id']}."
                )

            self._conn.execute(
                """
                UPDATE kv_knowledge SET
                    title = ?, content = ?, summary = ?, category = ?, content_hash = ?,
                    created_by = ?, updated_at = ?, provenance_json = ?, confidence = ?,
                    verification_status = ?, verified_at = ?, verified_by = ?,
                    verification_note = ?, revision = ?
                WHERE id = ?
                """,
                (
                    merged.title,
                    merged.content,
                    merged.summary,
                    merged.category,
                    merged.content_hash,
                    merged.created_by,
                    merged.updated_at,
                    json.dumps(merged.provenance.to_dict(), ensure_ascii=False),
                    merged.confidence,
                    merged.verification_status,
                    merged.verified_at,
                    merged.verified_by,
                    merged.verification_note,
                    merged.revision,
                    item_id,
                ),
            )
            self._set_tags(self._conn, item_id, merged.tags)
            if "sources" in changes and changes["sources"] is not None:
                self._replace_sources(self._conn, item_id, changes["sources"])
                merged.sources = self._sources_for(self._conn, item_id)
            self._sync_fts(self._conn, item_id, merged)
            changed = sorted(k for k in changes if k != "sources")
            self._add_history(
                self._conn,
                current,
                action="superseded_by_update",
                actor=actor,
                message=f"Previous revision before edit of fields: {', '.join(changed) or 'sources'}",
            )
            self._add_history(
                self._conn,
                merged,
                action="updated",
                actor=actor,
                message=f"Updated fields: {', '.join(changed) or 'sources'}",
            )
            self._conn.commit()
        return self.get_item(item_id) or merged

    def delete_item(self, item_id: int, actor: str = "operator") -> bool:
        """Delete a knowledge item while preserving its full history snapshot."""
        with self._lock, self._conn:
            row = self._conn.execute("SELECT * FROM kv_knowledge WHERE id = ?", (item_id,)).fetchone()
            if row is None:
                return False
            item = self._row_to_item(self._conn, row, include_relations=False, include_history=False)
            self._add_history(
                self._conn, item, action="deleted", actor=actor, message="Knowledge item deleted."
            )
            self._sync_fts(self._conn, item_id, None)
            self._conn.execute("DELETE FROM kv_knowledge WHERE id = ?", (item_id,))
            self._conn.commit()
        return True

    def set_verification(
        self,
        item_id: int,
        status: str,
        confidence: Optional[float] = None,
        verified_by: str = "operator",
        note: str = "",
    ) -> Optional[KnowledgeItem]:
        """Explicitly change verification status/confidence with an audit entry."""
        if status not in VALID_VERIFICATION_STATUSES:
            raise ValueError(f"Invalid verification_status '{status}'.")
        if status == "verified" and not str(verified_by or "").strip():
            raise ValueError("Verified records require verified_by for accountability.")
        with self._lock:
            current = self.get_item(item_id, include_relations=False)
            if current is None:
                return None
            new_conf = float(current.confidence if confidence is None else confidence)
            if status == "verified" and confidence is None and new_conf < CONFIRMED_CONFIDENCE_THRESHOLD:
                new_conf = CONFIRMED_CONFIDENCE_THRESHOLD
            return self.update_item(
                item_id,
                actor=verified_by or "operator",
                verification_status=status,
                confidence=new_conf,
                verified_at=utc_now_iso() if status in ("verified", "reviewed", "contradicted", "retracted") else None,
                verified_by=str(verified_by or "").strip() or None,
                verification_note=str(note or "").strip() or None,
            )

    # ------------------------------------------------------------------
    # Search & listing
    # ------------------------------------------------------------------

    def _search_rows(
        self,
        conn: sqlite3.Connection,
        query: str,
        limit: int,
    ) -> Tuple[List[sqlite3.Row], str]:
        q = query.strip()
        if not q:
            return [], "none"
        if self.fts_enabled:
            fts_query = self._fts_query(q)
            if fts_query:
                try:
                    rows = conn.execute(
                        """
                        SELECT k.* FROM kv_knowledge k
                        JOIN kv_knowledge_fts f ON CAST(f.knowledge_id AS INTEGER) = k.id
                        WHERE kv_knowledge_fts MATCH ?
                        ORDER BY rank, k.id DESC
                        LIMIT ?
                        """,
                        (fts_query, limit),
                    ).fetchall()
                    return rows, "fts5"
                except sqlite3.OperationalError:
                    pass
        like_q = f"%{q.lower()}%"
        rows = conn.execute(
            """
            SELECT k.* FROM kv_knowledge k
            WHERE LOWER(k.title) LIKE ? OR LOWER(k.summary) LIKE ? OR LOWER(k.content) LIKE ?
               OR LOWER(k.category) LIKE ?
               OR EXISTS (SELECT 1 FROM kv_knowledge_tags t WHERE t.knowledge_id = k.id AND t.tag LIKE ?)
            ORDER BY k.updated_at DESC, k.id DESC
            LIMIT ?
            """,
            (like_q, like_q, like_q, like_q, like_q, limit),
        ).fetchall()
        return rows, "like"

    def search_items(
        self,
        query: str,
        category: Optional[str] = None,
        tag: Optional[str] = None,
        verification_status: Optional[str] = None,
        min_confidence: Optional[float] = None,
        only_confirmed: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> Tuple[List[KnowledgeItem], str]:
        """Full-text search via FTS5 when available, with a safe LIKE fallback."""
        safe_limit = max(1, min(int(limit), 300))
        safe_offset = max(0, int(offset))
        with self._lock:
            rows, mode = self._search_rows(self._conn, query, safe_limit * 3 + safe_offset)
            items = [self._row_to_item(self._conn, r, include_relations=False) for r in rows]
        items = self._post_filter(
            items, category=category, tag=tag, verification_status=verification_status,
            min_confidence=min_confidence, only_confirmed=only_confirmed,
        )
        return items[safe_offset:safe_offset + safe_limit], mode

    @staticmethod
    def _post_filter(
        items: List[KnowledgeItem],
        category: Optional[str] = None,
        tag: Optional[str] = None,
        verification_status: Optional[str] = None,
        min_confidence: Optional[float] = None,
        only_confirmed: bool = False,
    ) -> List[KnowledgeItem]:
        out = items
        if category and normalize_category(category) != "all":
            cat = normalize_category(category)
            out = [i for i in out if i.category == cat]
        if tag and tag.strip().lower() != "all":
            wanted = normalize_tags([tag])[0] if normalize_tags([tag]) else tag.strip().lower()
            out = [i for i in out if wanted in i.tags]
        if verification_status and verification_status.lower() != "all":
            status = verification_status.lower()
            out = [i for i in out if i.verification_status == status]
        if min_confidence is not None:
            out = [i for i in out if i.confidence >= float(min_confidence)]
        if only_confirmed:
            out = [i for i in out if is_confirmed_fact(i.verification_status, i.confidence)]
        return out

    def list_items(
        self,
        category: Optional[str] = None,
        tag: Optional[str] = None,
        verification_status: Optional[str] = None,
        min_confidence: Optional[float] = None,
        only_confirmed: bool = False,
        search: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[KnowledgeItem]:
        safe_limit = max(1, min(int(limit), 300))
        safe_offset = max(0, int(offset))
        with self._lock:
            if search and search.strip():
                items, _ = self.search_items(
                    search, category=category, tag=tag, verification_status=verification_status,
                    min_confidence=min_confidence, only_confirmed=only_confirmed,
                    limit=safe_limit, offset=safe_offset,
                )
                return items
            clauses: List[str] = []
            params: List[Any] = []
            if category and normalize_category(category) != "all":
                clauses.append("category = ?")
                params.append(normalize_category(category))
            if tag and tag.strip().lower() != "all":
                tags = normalize_tags([tag])
                if tags:
                    clauses.append("EXISTS (SELECT 1 FROM kv_knowledge_tags t WHERE t.knowledge_id = kv_knowledge.id AND t.tag = ?)")
                    params.append(tags[0])
            if verification_status and verification_status.lower() != "all":
                clauses.append("verification_status = ?")
                params.append(verification_status.lower())
            if min_confidence is not None:
                clauses.append("confidence >= ?")
                params.append(float(min_confidence))
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = self._conn.execute(
                f"SELECT * FROM kv_knowledge {where} ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?",
                (*params, safe_limit * 3 + safe_offset, 0),
            ).fetchall()
            items = [self._row_to_item(self._conn, r, include_relations=False) for r in rows]
        items = self._post_filter(items, only_confirmed=only_confirmed)
        return items[safe_offset:safe_offset + safe_limit]

    def find_duplicates(
        self,
        title: Optional[str] = None,
        content: Optional[str] = None,
        item_id: Optional[int] = None,
        min_similarity: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Return exact-hash and near-duplicate candidates with similarity scores."""
        threshold = self.duplicate_similarity_threshold if min_similarity is None else float(min_similarity)
        matches: List[Dict[str, Any]] = []
        with self._lock:
            if item_id is not None and not (title and content):
                subject = self._conn.execute("SELECT title, content FROM kv_knowledge WHERE id = ?", (item_id,)).fetchone()
                if subject is not None:
                    title = title or subject["title"]
                    content = content or subject["content"]
            candidate_tokens = tokenize(f"{title or ''} {content or ''}")
            candidate_hash = compute_content_hash(title or "", content or "")
            rows = self._conn.execute("SELECT * FROM kv_knowledge").fetchall()
            for row in rows:
                if item_id is not None and row["id"] == item_id:
                    continue
                if candidate_hash and row["content_hash"] == candidate_hash:
                    matches.append({
                        "item_id": row["id"],
                        "title": row["title"],
                        "match_type": "exact",
                        "similarity": 1.0,
                        "verification_status": row["verification_status"],
                        "confidence": float(row["confidence"]),
                    })
                    continue
                if not candidate_tokens:
                    continue
                score = jaccard_similarity(candidate_tokens, tokenize(f"{row['title']} {row['content']}"))
                if score >= threshold:
                    matches.append({
                        "item_id": row["id"],
                        "title": row["title"],
                        "match_type": "similar",
                        "similarity": round(score, 4),
                        "verification_status": row["verification_status"],
                        "confidence": float(row["confidence"]),
                    })
        matches.sort(key=lambda m: (m["similarity"], m["item_id"]), reverse=True)
        return matches[:20]

    # ------------------------------------------------------------------
    # Sources, relationships, history
    # ------------------------------------------------------------------

    def add_source(self, item_id: int, source: SourceReference | Dict[str, Any]) -> Optional[SourceReference]:
        src = SourceReference.from_dict(source) if isinstance(source, dict) else source
        with self._lock, self._conn:
            if self._conn.execute("SELECT 1 FROM kv_knowledge WHERE id = ?", (item_id,)).fetchone() is None:
                return None
            cur = self._conn.execute(
                """
                INSERT INTO kv_sources (knowledge_id, title, url, citation, locator, retrieved_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item_id, src.title, src.url, src.citation, src.locator, src.retrieved_at),
            )
            self._conn.commit()
            src.source_id = int(cur.lastrowid)
            src.knowledge_id = item_id
            return src

    def delete_source(self, item_id: int, source_id: int) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "DELETE FROM kv_sources WHERE knowledge_id = ? AND source_id = ?", (item_id, source_id)
            )
            self._conn.commit()
            return cur.rowcount > 0

    def list_sources(self, item_id: int) -> List[SourceReference]:
        with self._lock:
            return self._sources_for(self._conn, item_id)

    def add_relationship(
        self,
        source_id: int,
        target_id: int,
        relation_type: str,
        note: str = "",
    ) -> Dict[str, Any]:
        rel = KnowledgeRelationship(
            source_id=int(source_id), target_id=int(target_id), relation_type=relation_type, note=note
        )
        rel.validate()
        with self._lock, self._conn:
            for kid in (rel.source_id, rel.target_id):
                if self._conn.execute("SELECT 1 FROM kv_knowledge WHERE id = ?", (kid,)).fetchone() is None:
                    raise ValueError(f"Knowledge item #{kid} does not exist.")
            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO kv_relationships (source_id, target_id, relation_type, note, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (rel.source_id, rel.target_id, rel.relation_type, rel.note, rel.created_at),
            )
            self._conn.commit()
            rel.relationship_id = int(cur.lastrowid) if cur.rowcount else None
            return rel.to_dict()

    def delete_relationship(self, item_id: int, relationship_id: int) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "DELETE FROM kv_relationships WHERE relationship_id = ? AND (source_id = ? OR target_id = ?)",
                (relationship_id, item_id, item_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def list_relationships(self, item_id: int) -> List[Dict[str, Any]]:
        with self._lock:
            return self._relationships_for(self._conn, item_id)

    def list_history(self, knowledge_id: Optional[int] = None, limit: int = 50) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with self._lock:
            if knowledge_id is not None:
                return self._history_for(self._conn, knowledge_id, limit=safe_limit)
            rows = self._conn.execute(
                "SELECT * FROM kv_history ORDER BY history_id DESC LIMIT ?", (safe_limit,)
            ).fetchall()
            return [self._history_row_to_dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Aggregates, export & backup
    # ------------------------------------------------------------------

    def categories(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT category, COUNT(*) AS count FROM kv_knowledge GROUP BY category ORDER BY count DESC, category ASC"
            ).fetchall()
            counts = {r["category"]: r["count"] for r in rows}
        return [{"category": c, "count": counts.get(c, 0)} for c in DEFAULT_CATEGORIES if counts.get(c, 0) > 0] + [
            {"category": c, "count": n} for c, n in counts.items() if c not in DEFAULT_CATEGORIES
        ]

    def tags(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT t.tag, COUNT(*) AS count FROM kv_knowledge_tags t
                GROUP BY t.tag ORDER BY count DESC, t.tag ASC
                """
            ).fetchall()
        return [{"tag": r["tag"], "count": r["count"]} for r in rows]

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            total = self._conn.execute("SELECT COUNT(*) FROM kv_knowledge").fetchone()[0]
            status_rows = self._conn.execute(
                "SELECT verification_status, COUNT(*) AS cnt, AVG(confidence) AS avg_conf FROM kv_knowledge GROUP BY verification_status"
            ).fetchall()
            confirmed = self._conn.execute(
                "SELECT COUNT(*) FROM kv_knowledge WHERE verification_status = 'verified' AND confidence >= ?",
                (CONFIRMED_CONFIDENCE_THRESHOLD,),
            ).fetchone()[0]
            tags_count = self._conn.execute("SELECT COUNT(*) FROM kv_tags").fetchone()[0]
            sources_count = self._conn.execute("SELECT COUNT(*) FROM kv_sources").fetchone()[0]
            rel_count = self._conn.execute("SELECT COUNT(*) FROM kv_relationships").fetchone()[0]
            hist_count = self._conn.execute("SELECT COUNT(*) FROM kv_history").fetchone()[0]
            cat_count = self._conn.execute("SELECT COUNT(DISTINCT category) FROM kv_knowledge").fetchone()[0]
            applied = self._conn.execute("SELECT version FROM kv_schema_migrations ORDER BY version").fetchall()
        by_status = {r["verification_status"]: r["cnt"] for r in status_rows}
        avg_conf = next((r["avg_conf"] for r in status_rows if r["avg_conf"] is not None), 0.0) if status_rows else 0.0
        backups = list(self._backup_dir.glob("*.db")) if self._backup_dir.exists() else []
        return {
            "total_items": total,
            "confirmed_facts": confirmed,
            "unverified_items": by_status.get("unverified", 0),
            "by_status": by_status,
            "average_confidence": round(float(avg_conf), 4),
            "categories_count": cat_count,
            "tags_count": tags_count,
            "sources_count": sources_count,
            "relationships_count": rel_count,
            "history_entries": hist_count,
            "fts_enabled": self.fts_enabled,
            "schema_version": self.schema_version,
            "migrations_applied": [int(r["version"]) for r in applied],
            "backup_count": len(backups),
            "db_path": str(self._db_path),
            "db_size_bytes": self._db_path.stat().st_size if self._db_path.exists() else 0,
            "confirmed_threshold": CONFIRMED_CONFIDENCE_THRESHOLD,
        }

    def _all_items(self, include_history: bool = False) -> List[KnowledgeItem]:
        """Load every knowledge item in bounded chunks (no export truncation)."""
        out: List[KnowledgeItem] = []
        offset = 0
        chunk = 100
        with self._lock:
            while True:
                rows = self._conn.execute(
                    "SELECT * FROM kv_knowledge ORDER BY id ASC LIMIT ? OFFSET ?", (chunk, offset)
                ).fetchall()
                if not rows:
                    break
                out.extend(
                    self._row_to_item(self._conn, r, include_relations=True, include_history=include_history)
                    for r in rows
                )
                offset += len(rows)
        return out

    def export_data(self, include_history: bool = True) -> Dict[str, Any]:
        """Complete provenance-preserving JSON-serializable vault export."""
        full_items = [
            item.to_dict(include_relations=True, include_history=include_history)
            for item in self._all_items(include_history=include_history)
        ]
        with self._lock:
            rel_rows = self._conn.execute("SELECT * FROM kv_relationships ORDER BY relationship_id ASC").fetchall()
        return {
            "format": "darck_knowledge_vault_export",
            "format_version": 1,
            "exported_at": utc_now_iso(),
            "schema_version": self.schema_version,
            "fts_enabled": self.fts_enabled,
            "disclaimer": _EXPORT_DISCLAIMER,
            "stats": self.stats(),
            "items": full_items,
            "relationships": [dict(r) for r in rel_rows],
            "history": self.list_history(limit=200) if include_history else [],
        }

    def export_markdown(self) -> str:
        """Human-readable markdown export that always labels epistemic status and provenance."""
        items = self._all_items()
        lines = [
            "# DARCK NEURAL CORE — Knowledge Vault Export",
            "",
            f"Exported: {utc_now_iso()} · Schema v{self.schema_version} · FTS5: {'ON' if self.fts_enabled else 'OFF'}",
            "",
            f"> {_EXPORT_DISCLAIMER}",
            "",
        ]
        for i in items:
            lines.extend([
                f"## [{i.verification_status.upper()} · {confidence_label(i.confidence)} {i.confidence:.2f}] {i.title}",
                "",
                f"- **Category:** {i.category}",
                f"- **Tags:** {', '.join(i.tags) if i.tags else 'none'}",
                f"- **Confirmed fact:** {'YES' if i.is_confirmed else 'NO'}",
                f"- **Provenance:** {i.provenance.origin_type} / {i.provenance.origin_ref}"
                + (f" (author: {i.provenance.author})" if i.provenance.author else ""),
                f"- **Collected:** {i.provenance.collected_at} · **Updated:** {i.updated_at} · **Revision:** {i.revision}",
            ])
            warning = verification_warning(i.verification_status, i.confidence)
            if warning:
                lines.append(f"- **Warning:** {warning}")
            if i.sources:
                lines.append("- **Sources:**")
                for s in i.sources:
                    lines.append(f"  - {s.title or s.citation or s.url or 'Untitled'}" + (f" — {s.url}" if s.url else ""))
            if i.relationships:
                lines.append("- **Relationships:** " + ", ".join(
                    f"{r['relation_type']} → #{r['related_title']}" for r in i.relationships
                ))
            lines.extend(["", i.content, ""])
        return "\n".join(lines)

    def backup(self, target_path: Optional[Path | str] = None) -> Path:
        """Create a consistent online SQLite backup without interrupting active connections."""
        self._backup_dir.mkdir(parents=True, exist_ok=True)
        if target_path is not None:
            target = Path(target_path)
            target.parent.mkdir(parents=True, exist_ok=True)
        else:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            target = self._backup_dir / f"vault_backup_{stamp}.db"
        with self._lock:
            dest = sqlite3.connect(str(target))
            try:
                self._conn.backup(dest)
            finally:
                dest.close()
        return target

    def prune_backups(self, keep: int = 10) -> int:
        """Explicitly prune auto-generated backups (never called by migrations)."""
        keep = max(1, min(int(keep), 100))
        files = sorted(
            [p for p in self._backup_dir.glob("*.db") if p.name.startswith(("vault_backup_", "pre_upgrade_"))],
            key=lambda p: p.name,
            reverse=True,
        )
        removed = 0
        for old in files[keep:]:
            old.unlink()
            removed += 1
        return removed

    def close(self) -> None:
        with self._lock:
            self._conn.close()
