"""
DARCK NEURAL CORE — Auto Learn SQLite Storage (Phase 07)
Lightweight stdlib sqlite3 persistence for approved research topics, real learning history,
learned documents, and per-day network/resource usage counters.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import DailyUsage, LearnedItem, LearningRun, ResearchTopic, utc_now_iso, utc_today


class AutoLearnStorage:
    """Thread-safe SQLite store for Phase 07 Auto Learn."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS learning_topics (
                    topic_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    query TEXT NOT NULL UNIQUE,
                    approved INTEGER NOT NULL DEFAULT 0,
                    approved_by TEXT NOT NULL DEFAULT '',
                    approved_at TEXT,
                    category TEXT NOT NULL DEFAULT 'research',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    interval_minutes INTEGER NOT NULL DEFAULT 120,
                    max_results INTEGER NOT NULL DEFAULT 5,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_run_at TEXT,
                    run_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS learning_runs (
                    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    topic_id INTEGER,
                    query TEXT NOT NULL,
                    trigger TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    status TEXT NOT NULL,
                    discovered INTEGER NOT NULL DEFAULT 0,
                    accepted INTEGER NOT NULL DEFAULT 0,
                    duplicates INTEGER NOT NULL DEFAULT 0,
                    blocked INTEGER NOT NULL DEFAULT 0,
                    quality_rejected INTEGER NOT NULL DEFAULT 0,
                    processed INTEGER NOT NULL DEFAULT 0,
                    vault_items INTEGER NOT NULL DEFAULT 0,
                    bytes_downloaded INTEGER NOT NULL DEFAULT 0,
                    requests_made INTEGER NOT NULL DEFAULT 0,
                    duration_ms REAL NOT NULL DEFAULT 0.0,
                    message TEXT NOT NULL DEFAULT '',
                    error TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_lruns_started ON learning_runs(started_at DESC);

                CREATE TABLE IF NOT EXISTS learned_items (
                    item_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER NOT NULL,
                    url TEXT NOT NULL,
                    canonical_url TEXT NOT NULL UNIQUE,
                    domain TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    quality_score REAL NOT NULL DEFAULT 0.0,
                    quality_grade TEXT NOT NULL DEFAULT '',
                    verification_status TEXT NOT NULL DEFAULT 'unverified',
                    content_hash TEXT NOT NULL DEFAULT '',
                    doc_id INTEGER,
                    vault_items_created INTEGER NOT NULL DEFAULT 0,
                    summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_litems_run ON learned_items(run_id);
                CREATE INDEX IF NOT EXISTS idx_litems_hash ON learned_items(content_hash);

                CREATE TABLE IF NOT EXISTS daily_usage (
                    day TEXT PRIMARY KEY,
                    requests INTEGER NOT NULL DEFAULT 0,
                    bytes_downloaded INTEGER NOT NULL DEFAULT 0,
                    documents INTEGER NOT NULL DEFAULT 0,
                    vault_items INTEGER NOT NULL DEFAULT 0,
                    runs INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS learning_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------------- State ----------------

    def get_state(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM learning_state WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row is not None else default

    def set_state(self, key: str, value: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO learning_state(key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, str(value), utc_now_iso()),
            )

    # ---------------- Topics ----------------

    @staticmethod
    def _topic_from_row(row: sqlite3.Row) -> ResearchTopic:
        return ResearchTopic(
            topic_id=row["topic_id"],
            query=row["query"],
            approved=bool(row["approved"]),
            approved_by=row["approved_by"],
            approved_at=row["approved_at"],
            category=row["category"],
            tags=json.loads(row["tags_json"] or "[]"),
            interval_minutes=row["interval_minutes"],
            max_results=row["max_results"],
            enabled=bool(row["enabled"]),
            last_run_at=row["last_run_at"],
            run_count=row["run_count"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def add_topic(self, topic: ResearchTopic) -> ResearchTopic:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO learning_topics(
                    query, approved, approved_by, approved_at, category, tags_json,
                    interval_minutes, max_results, enabled, last_run_at, run_count, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    topic.query, int(topic.approved), topic.approved_by, topic.approved_at,
                    topic.category, json.dumps(topic.tags), topic.interval_minutes,
                    topic.max_results, int(topic.enabled), topic.last_run_at, topic.run_count,
                    topic.created_at, topic.updated_at,
                ),
            )
            topic.topic_id = int(cur.lastrowid)
        return topic

    def get_topic(self, topic_id: int) -> Optional[ResearchTopic]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM learning_topics WHERE topic_id = ?", (topic_id,)).fetchone()
            return self._topic_from_row(row) if row is not None else None

    def get_topic_by_query(self, query: str) -> Optional[ResearchTopic]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM learning_topics WHERE query = ?", (query.strip(),)).fetchone()
            return self._topic_from_row(row) if row is not None else None

    def list_topics(self, approved_only: bool = False, enabled_only: bool = False) -> List[ResearchTopic]:
        clauses = []
        if approved_only:
            clauses.append("approved = 1")
        if enabled_only:
            clauses.append("enabled = 1")
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM learning_topics{where} ORDER BY updated_at DESC, topic_id DESC",
            ).fetchall()
        return [self._topic_from_row(r) for r in rows]

    def update_topic(self, topic_id: int, changes: Dict[str, Any]) -> Optional[ResearchTopic]:
        current = self.get_topic(topic_id)
        if current is None:
            return None
        allowed = {
            "approved", "approved_by", "approved_at", "category", "tags", "interval_minutes",
            "max_results", "enabled", "last_run_at", "run_count", "query",
        }
        updates = {k: v for k, v in changes.items() if k in allowed}
        if not updates:
            return current
        updates["updated_at"] = utc_now_iso()
        if "tags" in updates:
            updates["tags_json"] = json.dumps(updates.pop("tags"))
        if "approved" in updates:
            updates["approved"] = int(bool(updates["approved"]))
        if "enabled" in updates:
            updates["enabled"] = int(bool(updates["enabled"]))
        assignments = ", ".join(f"{k} = ?" for k in updates)
        with self._lock, self._conn:
            self._conn.execute(
                f"UPDATE learning_topics SET {assignments} WHERE topic_id = ?",
                (*updates.values(), topic_id),
            )
        return self.get_topic(topic_id)

    def delete_topic(self, topic_id: int) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM learning_topics WHERE topic_id = ?", (topic_id,))
            return cur.rowcount > 0

    # ---------------- Runs ----------------

    @staticmethod
    def _run_from_row(row: sqlite3.Row) -> LearningRun:
        return LearningRun(
            run_id=row["run_id"],
            topic_id=row["topic_id"],
            query=row["query"],
            trigger=row["trigger"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            status=row["status"],
            discovered=row["discovered"],
            accepted=row["accepted"],
            duplicates=row["duplicates"],
            blocked=row["blocked"],
            quality_rejected=row["quality_rejected"],
            processed=row["processed"],
            vault_items=row["vault_items"],
            bytes_downloaded=row["bytes_downloaded"],
            requests_made=row["requests_made"],
            duration_ms=row["duration_ms"],
            message=row["message"],
            error=row["error"],
        )

    def add_run(self, run: LearningRun) -> LearningRun:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO learning_runs(
                    topic_id, query, trigger, started_at, finished_at, status,
                    discovered, accepted, duplicates, blocked, quality_rejected,
                    processed, vault_items, bytes_downloaded, requests_made,
                    duration_ms, message, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.topic_id, run.query, run.trigger, run.started_at, run.finished_at,
                    run.status, run.discovered, run.accepted, run.duplicates, run.blocked,
                    run.quality_rejected, run.processed, run.vault_items, run.bytes_downloaded,
                    run.requests_made, run.duration_ms, run.message, run.error,
                ),
            )
            run.run_id = int(cur.lastrowid)
        return run

    def finish_run(self, run_id: int, changes: Dict[str, Any]) -> Optional[LearningRun]:
        allowed = {
            "finished_at", "status", "discovered", "accepted", "duplicates", "blocked",
            "quality_rejected", "processed", "vault_items", "bytes_downloaded",
            "requests_made", "duration_ms", "message", "error",
        }
        updates = {k: v for k, v in changes.items() if k in allowed}
        if not updates:
            return self.get_run(run_id)
        assignments = ", ".join(f"{k} = ?" for k in updates)
        with self._lock, self._conn:
            self._conn.execute(
                f"UPDATE learning_runs SET {assignments} WHERE run_id = ?",
                (*updates.values(), run_id),
            )
        return self.get_run(run_id)

    def get_run(self, run_id: int) -> Optional[LearningRun]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM learning_runs WHERE run_id = ?", (run_id,)).fetchone()
            return self._run_from_row(row) if row is not None else None

    def list_runs(self, limit: int = 50, status: Optional[str] = None) -> List[LearningRun]:
        where = " WHERE status = ?" if status else ""
        params = (status, limit) if status else (limit,)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM learning_runs{where} ORDER BY run_id DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._run_from_row(r) for r in rows]

    # ---------------- Learned Items ----------------

    @staticmethod
    def _item_from_row(row: sqlite3.Row) -> LearnedItem:
        return LearnedItem(
            item_id=row["item_id"],
            run_id=row["run_id"],
            url=row["url"],
            canonical_url=row["canonical_url"],
            domain=row["domain"],
            title=row["title"],
            quality_score=row["quality_score"],
            quality_grade=row["quality_grade"],
            verification_status=row["verification_status"],
            content_hash=row["content_hash"],
            doc_id=row["doc_id"],
            vault_items_created=row["vault_items_created"],
            summary=row["summary"],
            created_at=row["created_at"],
        )

    def has_url(self, canonical_url: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM learned_items WHERE canonical_url = ?", (canonical_url,)
            ).fetchone()
            return row is not None

    def has_hash(self, content_hash: str) -> bool:
        if not content_hash:
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM learned_items WHERE content_hash = ? LIMIT 1", (content_hash,)
            ).fetchone()
            return row is not None

    def add_item(self, item: LearnedItem) -> LearnedItem:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO learned_items(
                    run_id, url, canonical_url, domain, title, quality_score, quality_grade,
                    verification_status, content_hash, doc_id, vault_items_created, summary, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.run_id, item.url, item.canonical_url, item.domain, item.title,
                    item.quality_score, item.quality_grade, item.verification_status,
                    item.content_hash, item.doc_id, item.vault_items_created, item.summary,
                    item.created_at,
                ),
            )
            item.item_id = int(cur.lastrowid)
        return item

    def list_items(self, limit: int = 80, grade: Optional[str] = None) -> List[LearnedItem]:
        where = " WHERE quality_grade = ?" if grade else ""
        params = (grade, limit) if grade else (limit,)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM learned_items{where} ORDER BY item_id DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._item_from_row(r) for r in rows]

    # ---------------- Daily Usage ----------------

    def get_daily_usage(self, day: Optional[str] = None) -> DailyUsage:
        day = day or utc_today()
        with self._lock:
            row = self._conn.execute("SELECT * FROM daily_usage WHERE day = ?", (day,)).fetchone()
            if row is None:
                return DailyUsage(day=day)
            return DailyUsage(
                day=row["day"],
                requests=row["requests"],
                bytes_downloaded=row["bytes_downloaded"],
                documents=row["documents"],
                vault_items=row["vault_items"],
                runs=row["runs"],
            )

    def increment_daily(self, day: Optional[str] = None, **fields: int) -> DailyUsage:
        day = day or utc_today()
        allowed = {"requests", "bytes_downloaded", "documents", "vault_items", "runs"}
        updates = {k: int(v) for k, v in fields.items() if k in allowed and int(v) > 0}
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO daily_usage(day) VALUES (?)", (day,)
            )
            if updates:
                assignments = ", ".join(f"{k} = {k} + ?" for k in updates)
                self._conn.execute(
                    f"UPDATE daily_usage SET {assignments} WHERE day = ?",
                    (*updates.values(), day),
                )
        return self.get_daily_usage(day)

    def list_daily_usage(self, limit: int = 14) -> List[DailyUsage]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM daily_usage ORDER BY day DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            DailyUsage(
                day=r["day"], requests=r["requests"], bytes_downloaded=r["bytes_downloaded"],
                documents=r["documents"], vault_items=r["vault_items"], runs=r["runs"],
            )
            for r in rows
        ]

    def stats(self, day: Optional[str] = None) -> Dict[str, Any]:
        day = day or utc_today()
        with self._lock:
            topics = self._conn.execute("SELECT COUNT(*) AS n FROM learning_topics").fetchone()["n"]
            approved = self._conn.execute("SELECT COUNT(*) AS n FROM learning_topics WHERE approved = 1 AND enabled = 1").fetchone()["n"]
            runs = self._conn.execute("SELECT COUNT(*) AS n FROM learning_runs").fetchone()["n"]
            items = self._conn.execute("SELECT COUNT(*) AS n FROM learned_items").fetchone()["n"]
            high = self._conn.execute("SELECT COUNT(*) AS n FROM learned_items WHERE quality_grade = 'high'").fetchone()["n"]
        usage = self.get_daily_usage(day)
        return {
            "total_topics": topics,
            "approved_active_topics": approved,
            "total_runs": runs,
            "total_learned_items": items,
            "high_quality_items": high,
            "today": usage.to_dict(),
        }
