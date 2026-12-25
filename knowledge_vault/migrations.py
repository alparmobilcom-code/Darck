"""
DARCK NEURAL CORE — Knowledge Vault Database Migrations (Phase 05)
Versioned, additive SQLite migrations. Existing tables and rows are never dropped;
a timestamped SQLite backup is taken before any schema upgrade.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .models import utc_now_iso


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    up: Callable[[sqlite3.Connection], None]


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, column_ddl: str) -> bool:
    """Add a column only when absent, so upgrades remain idempotent and non-destructive."""
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column in cols:
        return False
    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column_ddl}")
    return True


def _migration_v1(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS kv_knowledge (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT 'general',
            content_hash TEXT NOT NULL,
            created_by TEXT NOT NULL DEFAULT 'operator',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS kv_tags (
            tag TEXT PRIMARY KEY
        );

        CREATE TABLE IF NOT EXISTS kv_knowledge_tags (
            knowledge_id INTEGER NOT NULL,
            tag TEXT NOT NULL,
            PRIMARY KEY (knowledge_id, tag),
            FOREIGN KEY (knowledge_id) REFERENCES kv_knowledge(id) ON DELETE CASCADE,
            FOREIGN KEY (tag) REFERENCES kv_tags(tag) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS kv_sources (
            source_id INTEGER PRIMARY KEY AUTOINCREMENT,
            knowledge_id INTEGER NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            url TEXT,
            citation TEXT NOT NULL DEFAULT '',
            locator TEXT NOT NULL DEFAULT '',
            retrieved_at TEXT NOT NULL,
            FOREIGN KEY (knowledge_id) REFERENCES kv_knowledge(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS kv_relationships (
            relationship_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id INTEGER NOT NULL,
            target_id INTEGER NOT NULL,
            relation_type TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE (source_id, target_id, relation_type),
            FOREIGN KEY (source_id) REFERENCES kv_knowledge(id) ON DELETE CASCADE,
            FOREIGN KEY (target_id) REFERENCES kv_knowledge(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS kv_history (
            history_id INTEGER PRIMARY KEY AUTOINCREMENT,
            knowledge_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            revision INTEGER NOT NULL,
            snapshot_json TEXT NOT NULL,
            actor TEXT NOT NULL DEFAULT 'operator',
            message TEXT NOT NULL DEFAULT '',
            changed_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_kv_knowledge_category ON kv_knowledge(category);
        CREATE INDEX IF NOT EXISTS idx_kv_knowledge_hash ON kv_knowledge(content_hash);
        CREATE INDEX IF NOT EXISTS idx_kv_knowledge_updated ON kv_knowledge(updated_at);
        CREATE INDEX IF NOT EXISTS idx_kv_kt_tag ON kv_knowledge_tags(tag);
        CREATE INDEX IF NOT EXISTS idx_kv_sources_knowledge ON kv_sources(knowledge_id);
        CREATE INDEX IF NOT EXISTS idx_kv_rel_source ON kv_relationships(source_id);
        CREATE INDEX IF NOT EXISTS idx_kv_rel_target ON kv_relationships(target_id);
        CREATE INDEX IF NOT EXISTS idx_kv_history_knowledge ON kv_history(knowledge_id);
        """
    )


def _migration_v2(conn: sqlite3.Connection) -> None:
    """Additive provenance, confidence, verification, and revision columns."""
    _ensure_column(conn, "kv_knowledge", "provenance_json", "provenance_json TEXT")
    _ensure_column(conn, "kv_knowledge", "confidence", "confidence REAL NOT NULL DEFAULT 0.5")
    _ensure_column(
        conn, "kv_knowledge", "verification_status", "verification_status TEXT NOT NULL DEFAULT 'unverified'"
    )
    _ensure_column(conn, "kv_knowledge", "verified_at", "verified_at TEXT")
    _ensure_column(conn, "kv_knowledge", "verified_by", "verified_by TEXT")
    _ensure_column(conn, "kv_knowledge", "verification_note", "verification_note TEXT")
    _ensure_column(conn, "kv_knowledge", "revision", "revision INTEGER NOT NULL DEFAULT 1")

    # Legacy records are honestly backfilled as unverified imports, never as confirmed facts.
    import json

    legacy_rows = conn.execute(
        "SELECT id, provenance_json FROM kv_knowledge WHERE provenance_json IS NULL OR TRIM(provenance_json) = ''"
    ).fetchall()
    for row in legacy_rows:
        provenance = {
            "origin_type": "import",
            "origin_ref": f"legacy:v1:id:{row['id']}",
            "author": "",
            "method": "schema_v2_backfill",
            "source_url": None,
            "collected_at": utc_now_iso(),
        }
        conn.execute(
            "UPDATE kv_knowledge SET provenance_json = ?, verification_status = 'unverified', confidence = 0.5 WHERE id = ?",
            (json.dumps(provenance, ensure_ascii=False), row["id"]),
        )

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_kv_knowledge_status ON kv_knowledge(verification_status, confidence)"
    )


MIGRATIONS: List[Migration] = [
    Migration(1, "initial_knowledge_schema", _migration_v1),
    Migration(2, "provenance_confidence_verification", _migration_v2),
]
LATEST_SCHEMA_VERSION = MIGRATIONS[-1].version


class MigrationManager:
    """Applies pending additive migrations with pre-upgrade backup and FTS5 setup."""

    def __init__(
        self,
        db_path: Path | str,
        backup_dir: Optional[Path | str] = None,
        auto_backup: bool = True,
        on_backup: Optional[Callable[[Path], None]] = None,
        on_migration: Optional[Callable[[int, str], None]] = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.backup_dir = Path(backup_dir) if backup_dir is not None else self.db_path.parent / "backups"
        self.auto_backup = auto_backup
        self.on_backup = on_backup
        self.on_migration = on_migration
        self.fts_enabled = False
        self.applied: List[Dict[str, object]] = []

    def _backup(self, conn: sqlite3.Connection, from_version: int, to_version: int) -> Optional[Path]:
        if not self.auto_backup:
            return None
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        target = self.backup_dir / f"pre_upgrade_v{from_version}_to_v{to_version}_{stamp}.db"
        dest = sqlite3.connect(str(target))
        try:
            conn.backup(dest)
        finally:
            dest.close()
        if self.on_backup is not None:
            self.on_backup(target)
        return target

    def migrate(self, conn: sqlite3.Connection) -> Dict[str, object]:
        """Apply all pending migrations; never drops tables or deletes existing rows."""
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS kv_schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        conn.commit()

        applied_rows = conn.execute("SELECT version, name, applied_at FROM kv_schema_migrations ORDER BY version").fetchall()
        applied_versions = {int(r["version"]) for r in applied_rows}
        pending = [m for m in MIGRATIONS if m.version not in applied_versions]
        current_version = max(applied_versions) if applied_versions else 0
        backup_path: Optional[Path] = None

        if pending:
            existing_tables = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            ).fetchone()[0]
            if existing_tables > 1 or applied_versions:
                backup_path = self._backup(conn, current_version, pending[-1].version)

        for migration in pending:
            migration.up(conn)
            conn.execute(
                "INSERT INTO kv_schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (migration.version, migration.name, utc_now_iso()),
            )
            conn.commit()
            if self.on_migration is not None:
                self.on_migration(migration.version, migration.name)

        applied_rows = conn.execute("SELECT version, name, applied_at FROM kv_schema_migrations ORDER BY version").fetchall()
        self.applied = [dict(r) for r in applied_rows]
        self.fts_enabled = self.ensure_fts(conn)
        return {
            "schema_version": LATEST_SCHEMA_VERSION,
            "applied": self.applied,
            "migrations_run": [m.version for m in pending],
            "backup_path": str(backup_path) if backup_path else None,
            "fts_enabled": self.fts_enabled,
        }

    def ensure_fts(self, conn: sqlite3.Connection) -> bool:
        """Create/populate the FTS5 virtual index when available; no-op otherwise."""
        try:
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS kv_knowledge_fts USING fts5(
                    knowledge_id UNINDEXED,
                    title,
                    summary,
                    content,
                    tags,
                    category
                )
                """
            )
        except sqlite3.OperationalError:
            return False

        indexed = conn.execute("SELECT COUNT(*) FROM kv_knowledge_fts").fetchone()[0]
        total = conn.execute("SELECT COUNT(*) FROM kv_knowledge").fetchone()[0]
        if indexed < total:
            conn.execute("DELETE FROM kv_knowledge_fts")
            rows = conn.execute(
                """
                SELECT k.id, k.title, k.summary, k.content, k.category,
                       COALESCE((SELECT GROUP_CONCAT(tag, ' ') FROM kv_knowledge_tags WHERE knowledge_id = k.id), '') AS tags
                FROM kv_knowledge k
                """
            ).fetchall()
            for row in rows:
                conn.execute(
                    """
                    INSERT INTO kv_knowledge_fts (knowledge_id, title, summary, content, tags, category)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (row["id"], row["title"], row["summary"], row["content"], row["tags"], row["category"]),
                )
            conn.commit()
        return True
