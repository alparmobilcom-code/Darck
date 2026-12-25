"""
DARCK NEURAL CORE — Knowledge Vault Store & Document Index (Phase 04)
Lightweight SQLite persistence with FTS5 full-text search (LIKE fallback if unavailable),
SHA-256 content deduplication, attributed facts, and Deep Reader processing history.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import AnalyzedDocument, AttributedFact, ProcessingHistoryEntry


class KnowledgeVaultStore:
    """Thread-safe SQLite store backing Deep Reader -> Knowledge Vault integration."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._fts_enabled = False
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS vault_documents (
                    doc_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    original_filename TEXT NOT NULL,
                    file_format TEXT NOT NULL,
                    source_url TEXT,
                    source_ref TEXT NOT NULL,
                    content_hash TEXT NOT NULL UNIQUE,
                    classification TEXT NOT NULL,
                    language TEXT NOT NULL,
                    language_confidence REAL NOT NULL,
                    summary TEXT NOT NULL,
                    summary_provider TEXT NOT NULL,
                    keywords_json TEXT NOT NULL,
                    topics_json TEXT NOT NULL,
                    char_count INTEGER NOT NULL,
                    word_count INTEGER NOT NULL,
                    page_count INTEGER,
                    file_size_bytes INTEGER NOT NULL,
                    excerpt TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS vault_facts (
                    fact_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    doc_id INTEGER NOT NULL,
                    statement TEXT NOT NULL,
                    source_ref TEXT NOT NULL,
                    page_number INTEGER,
                    section_label TEXT,
                    FOREIGN KEY (doc_id) REFERENCES vault_documents(doc_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS reader_history (
                    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    filename TEXT NOT NULL,
                    file_format TEXT NOT NULL,
                    status TEXT NOT NULL,
                    source_url TEXT,
                    file_size_bytes INTEGER NOT NULL,
                    duration_ms REAL NOT NULL,
                    doc_id INTEGER,
                    summary_provider TEXT,
                    message TEXT NOT NULL,
                    processed_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_vdocs_class ON vault_documents(classification);
                CREATE INDEX IF NOT EXISTS idx_vdocs_lang ON vault_documents(language);
                CREATE INDEX IF NOT EXISTS idx_vfacts_doc ON vault_facts(doc_id);
                """
            )
            self._conn.execute("PRAGMA foreign_keys = ON")
            try:
                self._conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS vault_documents_fts USING fts5(
                        doc_id UNINDEXED,
                        title,
                        summary,
                        keywords,
                        excerpt
                    )
                    """
                )
                self._fts_enabled = True
            except sqlite3.OperationalError:
                self._fts_enabled = False

    def find_by_hash(self, content_hash: str) -> Optional[AnalyzedDocument]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM vault_documents WHERE content_hash = ? LIMIT 1", (content_hash,)
            ).fetchone()
            return self._row_to_doc(row) if row else None

    def save_document(self, doc: AnalyzedDocument) -> tuple[bool, AnalyzedDocument]:
        """Persist document + attributed facts + FTS entry. Enforces duplicate content detection."""
        with self._lock, self._conn:
            try:
                cur = self._conn.execute(
                    """
                    INSERT INTO vault_documents (
                        title, original_filename, file_format, source_url, source_ref,
                        content_hash, classification, language, language_confidence,
                        summary, summary_provider, keywords_json, topics_json,
                        char_count, word_count, page_count, file_size_bytes, excerpt, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc.title,
                        doc.original_filename,
                        doc.file_format,
                        doc.source_url,
                        doc.source_ref,
                        doc.content_hash,
                        doc.classification,
                        doc.language,
                        doc.language_confidence,
                        doc.summary,
                        doc.summary_provider,
                        json.dumps(doc.keywords, ensure_ascii=False),
                        json.dumps(doc.topics, ensure_ascii=False),
                        doc.char_count,
                        doc.word_count,
                        doc.page_count,
                        doc.file_size_bytes,
                        doc.excerpt,
                        doc.created_at,
                    ),
                )
                doc.doc_id = cur.lastrowid

                for fact in doc.facts:
                    self._conn.execute(
                        """
                        INSERT INTO vault_facts (doc_id, statement, source_ref, page_number, section_label)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (doc.doc_id, fact.statement, fact.source_ref, fact.page_number, fact.section_label),
                    )

                if self._fts_enabled:
                    self._conn.execute(
                        """
                        INSERT INTO vault_documents_fts (doc_id, title, summary, keywords, excerpt)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (doc.doc_id, doc.title, doc.summary, " ".join(doc.keywords), doc.excerpt),
                    )
                return True, doc
            except sqlite3.IntegrityError:
                existing = self._conn.execute(
                    "SELECT * FROM vault_documents WHERE content_hash = ? LIMIT 1",
                    (doc.content_hash,),
                ).fetchone()
                return False, self._row_to_doc(existing) if existing else doc

    def get_document(self, doc_id: int) -> Optional[AnalyzedDocument]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM vault_documents WHERE doc_id = ?", (doc_id,)
            ).fetchone()
            return self._row_to_doc(row) if row else None

    def list_documents(
        self,
        classification: Optional[str] = None,
        file_format: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 100,
    ) -> List[AnalyzedDocument]:
        safe_limit = max(1, min(limit, 300))
        with self._lock:
            if search and search.strip():
                q = search.strip()
                if self._fts_enabled:
                    # Quote query tokens safely so user input cannot break FTS5 syntax
                    safe_terms = [
                        '"' + tok.replace('"', "") + '"'
                        for tok in q.split()
                        if tok.strip()
                    ]
                    fts_query = " AND ".join(safe_terms)
                    if fts_query:
                        rows = self._conn.execute(
                            """
                            SELECT d.* FROM vault_documents d
                            JOIN vault_documents_fts f ON CAST(f.doc_id AS INTEGER) = d.doc_id
                            WHERE vault_documents_fts MATCH ?
                            ORDER BY d.doc_id DESC LIMIT ?
                            """,
                            (fts_query, safe_limit),
                        ).fetchall()
                        docs = [self._row_to_doc(r) for r in rows]
                        return self._apply_post_filters(docs, classification, file_format)

                like_q = f"%{q.lower()}%"
                rows = self._conn.execute(
                    """
                    SELECT * FROM vault_documents
                    WHERE LOWER(title) LIKE ? OR LOWER(summary) LIKE ? OR LOWER(keywords_json) LIKE ? OR LOWER(excerpt) LIKE ?
                    ORDER BY doc_id DESC LIMIT ?
                    """,
                    (like_q, like_q, like_q, like_q, safe_limit),
                ).fetchall()
                docs = [self._row_to_doc(r) for r in rows]
                return self._apply_post_filters(docs, classification, file_format)

            clauses: List[str] = []
            params: List[Any] = []
            if classification and classification.lower() != "all":
                clauses.append("classification = ?")
                params.append(classification.lower())
            if file_format and file_format.lower() != "all":
                clauses.append("file_format = ?")
                params.append(file_format.lower())
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            params.append(safe_limit)
            rows = self._conn.execute(
                f"SELECT * FROM vault_documents {where} ORDER BY doc_id DESC LIMIT ?",
                params,
            ).fetchall()
            return [self._row_to_doc(r) for r in rows]

    @staticmethod
    def _apply_post_filters(
        docs: List[AnalyzedDocument],
        classification: Optional[str],
        file_format: Optional[str],
    ) -> List[AnalyzedDocument]:
        out = docs
        if classification and classification.lower() != "all":
            out = [d for d in out if d.classification == classification.lower()]
        if file_format and file_format.lower() != "all":
            out = [d for d in out if d.file_format == file_format.lower()]
        return out

    def delete_document(self, doc_id: int) -> bool:
        with self._lock, self._conn:
            if self._fts_enabled:
                self._conn.execute("DELETE FROM vault_documents_fts WHERE CAST(doc_id AS INTEGER) = ?", (doc_id,))
            cur = self._conn.execute("DELETE FROM vault_documents WHERE doc_id = ?", (doc_id,))
            return cur.rowcount > 0

    def add_history(self, entry: ProcessingHistoryEntry) -> ProcessingHistoryEntry:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO reader_history (
                    filename, file_format, status, source_url, file_size_bytes,
                    duration_ms, doc_id, summary_provider, message, processed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.filename,
                    entry.file_format,
                    entry.status,
                    entry.source_url,
                    entry.file_size_bytes,
                    entry.duration_ms,
                    entry.doc_id,
                    entry.summary_provider,
                    entry.message,
                    entry.processed_at,
                ),
            )
            entry.history_id = cur.lastrowid
        return entry

    def list_history(self, limit: int = 50) -> List[ProcessingHistoryEntry]:
        safe_limit = max(1, min(limit, 200))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM reader_history ORDER BY history_id DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
        return [
            ProcessingHistoryEntry(
                history_id=r["history_id"],
                filename=r["filename"],
                file_format=r["file_format"],
                status=r["status"],
                source_url=r["source_url"],
                file_size_bytes=r["file_size_bytes"],
                duration_ms=r["duration_ms"],
                doc_id=r["doc_id"],
                summary_provider=r["summary_provider"],
                message=r["message"],
                processed_at=r["processed_at"],
            )
            for r in rows
        ]

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            doc_count = self._conn.execute("SELECT COUNT(*) FROM vault_documents").fetchone()[0]
            fact_count = self._conn.execute("SELECT COUNT(*) FROM vault_facts").fetchone()[0]
            hist_count = self._conn.execute("SELECT COUNT(*) FROM reader_history").fetchone()[0]
            fmt_rows = self._conn.execute(
                "SELECT file_format, COUNT(*) AS cnt FROM vault_documents GROUP BY file_format"
            ).fetchall()
            cls_rows = self._conn.execute(
                "SELECT classification, COUNT(*) AS cnt FROM vault_documents GROUP BY classification"
            ).fetchall()
        return {
            "documents_indexed": doc_count,
            "facts_extracted": fact_count,
            "history_entries": hist_count,
            "fts_enabled": self._fts_enabled,
            "by_format": {r["file_format"]: r["cnt"] for r in fmt_rows},
            "by_classification": {r["classification"]: r["cnt"] for r in cls_rows},
        }

    def _row_to_doc(self, row: sqlite3.Row) -> AnalyzedDocument:
        fact_rows = self._conn.execute(
            "SELECT statement, source_ref, page_number, section_label FROM vault_facts WHERE doc_id = ? ORDER BY fact_id ASC",
            (row["doc_id"],),
        ).fetchall()
        facts = [
            AttributedFact(
                statement=fr["statement"],
                source_ref=fr["source_ref"],
                page_number=fr["page_number"],
                section_label=fr["section_label"],
            )
            for fr in fact_rows
        ]
        return AnalyzedDocument(
            doc_id=row["doc_id"],
            title=row["title"],
            original_filename=row["original_filename"],
            file_format=row["file_format"],
            source_url=row["source_url"],
            source_ref=row["source_ref"],
            content_hash=row["content_hash"],
            classification=row["classification"],
            language=row["language"],
            language_confidence=row["language_confidence"],
            summary=row["summary"],
            summary_provider=row["summary_provider"],
            keywords=json.loads(row["keywords_json"]),
            topics=json.loads(row["topics_json"]),
            facts=facts,
            char_count=row["char_count"],
            word_count=row["word_count"],
            page_count=row["page_count"],
            file_size_bytes=row["file_size_bytes"],
            excerpt=row["excerpt"],
            created_at=row["created_at"],
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()
