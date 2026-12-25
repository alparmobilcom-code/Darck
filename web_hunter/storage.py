"""
DARCK NEURAL CORE — Web Hunter SQLite Storage (Phase 03)
Lightweight stdlib sqlite3 persistence for queries, discovered sources (UNIQUE URL dedup),
and search execution history.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import DiscoveredSource, SearchHistoryEntry, SearchQuery, utc_now_iso


class HunterStorage:
    """Thread-safe SQLite store for Web Hunter."""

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
                CREATE TABLE IF NOT EXISTS search_queries (
                    query_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    query_text TEXT NOT NULL UNIQUE,
                    provider TEXT NOT NULL DEFAULT '',
                    max_results INTEGER NOT NULL DEFAULT 5,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_run_at TEXT,
                    run_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS discovered_sources (
                    source_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    retrieval_date TEXT NOT NULL,
                    publication_date TEXT,
                    content_type TEXT NOT NULL,
                    verification_status TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT '',
                    query_text TEXT NOT NULL DEFAULT '',
                    http_status INTEGER,
                    notes TEXT,
                    snippet TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS search_history (
                    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    query_text TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    executed_at TEXT NOT NULL,
                    results_found INTEGER NOT NULL,
                    sources_saved INTEGER NOT NULL,
                    duplicates_skipped INTEGER NOT NULL,
                    blocked_or_filtered INTEGER NOT NULL,
                    errors INTEGER NOT NULL,
                    duration_ms REAL NOT NULL,
                    status TEXT NOT NULL,
                    error_message TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_sources_domain ON discovered_sources(domain);
                CREATE INDEX IF NOT EXISTS idx_sources_status ON discovered_sources(verification_status);
                """
            )

    # ---------------- Queries ----------------

    def add_query(self, query_text: str, provider: str = "", max_results: int = 5) -> SearchQuery:
        cleaned = query_text.strip()
        if not cleaned:
            raise ValueError("Query text cannot be empty.")
        now = utc_now_iso()
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO search_queries (query_text, provider, max_results, enabled, created_at)
                VALUES (?, ?, ?, 1, ?)
                ON CONFLICT(query_text) DO UPDATE SET
                    provider = excluded.provider,
                    max_results = excluded.max_results,
                    enabled = 1
                """,
                (cleaned, provider.strip(), max(1, min(max_results, 25)), now),
            )
            row = self._conn.execute(
                "SELECT * FROM search_queries WHERE query_text = ?", (cleaned,)
            ).fetchone()
        return self._row_to_query(row)

    def list_queries(self) -> List[SearchQuery]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM search_queries ORDER BY query_id DESC"
            ).fetchall()
        return [self._row_to_query(r) for r in rows]

    def get_query(self, query_id: int) -> Optional[SearchQuery]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM search_queries WHERE query_id = ?", (query_id,)
            ).fetchone()
        return self._row_to_query(row) if row else None

    def delete_query(self, query_id: int) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM search_queries WHERE query_id = ?", (query_id,))
            return cur.rowcount > 0

    def mark_query_ran(self, query_text: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE search_queries
                SET last_run_at = ?, run_count = run_count + 1
                WHERE query_text = ?
                """,
                (utc_now_iso(), query_text.strip()),
            )

    @staticmethod
    def _row_to_query(row: sqlite3.Row) -> SearchQuery:
        return SearchQuery(
            query_id=row["query_id"],
            query_text=row["query_text"],
            provider=row["provider"],
            max_results=row["max_results"],
            enabled=bool(row["enabled"]),
            last_run_at=row["last_run_at"],
            run_count=row["run_count"],
            created_at=row["created_at"],
        )

    # ---------------- Sources ----------------

    def has_url(self, canonical_url: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM discovered_sources WHERE url = ? LIMIT 1", (canonical_url,)
            ).fetchone()
        return row is not None

    def save_source(self, source: DiscoveredSource) -> tuple[bool, DiscoveredSource]:
        """Insert a discovered source. Returns (inserted_new, source) enforcing duplicate detection."""
        with self._lock, self._conn:
            try:
                cur = self._conn.execute(
                    """
                    INSERT INTO discovered_sources (
                        url, title, domain, retrieval_date, publication_date,
                        content_type, verification_status, provider, query_text,
                        http_status, notes, snippet
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        source.url,
                        source.title,
                        source.domain,
                        source.retrieval_date,
                        source.publication_date,
                        source.content_type,
                        source.verification_status,
                        source.provider,
                        source.query_text,
                        source.http_status,
                        source.notes,
                        source.snippet,
                    ),
                )
                source.source_id = cur.lastrowid
                return True, source
            except sqlite3.IntegrityError:
                return False, source

    def list_sources(
        self,
        status: Optional[str] = None,
        domain: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 100,
    ) -> List[DiscoveredSource]:
        clauses: List[str] = []
        params: List[Any] = []
        if status and status.lower() != "all":
            clauses.append("verification_status = ?")
            params.append(status.lower())
        if domain:
            clauses.append("LOWER(domain) LIKE ?")
            params.append(f"%{domain.strip().lower()}%")
        if search:
            q = f"%{search.strip().lower()}%"
            clauses.append("(LOWER(title) LIKE ? OR LOWER(url) LIKE ? OR LOWER(query_text) LIKE ?)")
            params.extend([q, q, q])

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_limit = max(1, min(limit, 500))
        params.append(safe_limit)
        sql = f"SELECT * FROM discovered_sources {where} ORDER BY source_id DESC LIMIT ?"

        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_source(r) for r in rows]

    def delete_source(self, source_id: int) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM discovered_sources WHERE source_id = ?", (source_id,))
            return cur.rowcount > 0

    @staticmethod
    def _row_to_source(row: sqlite3.Row) -> DiscoveredSource:
        return DiscoveredSource(
            source_id=row["source_id"],
            url=row["url"],
            title=row["title"],
            domain=row["domain"],
            retrieval_date=row["retrieval_date"],
            publication_date=row["publication_date"],
            content_type=row["content_type"],
            verification_status=row["verification_status"],
            provider=row["provider"],
            query_text=row["query_text"],
            http_status=row["http_status"],
            notes=row["notes"],
            snippet=row["snippet"],
        )

    # ---------------- History ----------------

    def add_history(self, entry: SearchHistoryEntry) -> SearchHistoryEntry:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO search_history (
                    query_text, provider, executed_at, results_found, sources_saved,
                    duplicates_skipped, blocked_or_filtered, errors, duration_ms, status, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.query_text,
                    entry.provider,
                    entry.executed_at,
                    entry.results_found,
                    entry.sources_saved,
                    entry.duplicates_skipped,
                    entry.blocked_or_filtered,
                    entry.errors,
                    entry.duration_ms,
                    entry.status,
                    entry.error_message,
                ),
            )
            entry.history_id = cur.lastrowid
        return entry

    def list_history(self, limit: int = 50) -> List[SearchHistoryEntry]:
        safe_limit = max(1, min(limit, 200))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM search_history ORDER BY history_id DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
        return [
            SearchHistoryEntry(
                history_id=r["history_id"],
                query_text=r["query_text"],
                provider=r["provider"],
                executed_at=r["executed_at"],
                results_found=r["results_found"],
                sources_saved=r["sources_saved"],
                duplicates_skipped=r["duplicates_skipped"],
                blocked_or_filtered=r["blocked_or_filtered"],
                errors=r["errors"],
                duration_ms=r["duration_ms"],
                status=r["status"],
                error_message=r["error_message"],
            )
            for r in rows
        ]

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            q_count = self._conn.execute("SELECT COUNT(*) FROM search_queries").fetchone()[0]
            s_count = self._conn.execute("SELECT COUNT(*) FROM discovered_sources").fetchone()[0]
            h_count = self._conn.execute("SELECT COUNT(*) FROM search_history").fetchone()[0]
            rows = self._conn.execute(
                "SELECT verification_status, COUNT(*) AS cnt FROM discovered_sources GROUP BY verification_status"
            ).fetchall()
        by_status = {r["verification_status"]: r["cnt"] for r in rows}
        return {
            "saved_queries": q_count,
            "discovered_sources": s_count,
            "history_runs": h_count,
            "by_status": by_status,
        }

    def close(self) -> None:
        with self._lock:
            self._conn.close()
