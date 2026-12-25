"""
DARCK NEURAL CORE — Shadow Memory Additive Migrations (Phase 06)
Versioned, non-destructive SQLite migrations. Existing tables/rows are never dropped;
a timestamped SQLite backup is created before any schema upgrade.
Legacy v1 rows are quarantined (unapproved) until the user explicitly approves them.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .models import utc_now_iso
from .privacy import screen_text


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    up: Callable[[sqlite3.Connection], None]


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> bool:
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column in cols:
        return False
    conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")
    return True


def _migration_v1(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sm_memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'note',
            importance REAL NOT NULL DEFAULT 0.5,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            content_hash TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sm_tags (
            tag TEXT PRIMARY KEY
        );

        CREATE TABLE IF NOT EXISTS sm_memory_tags (
            memory_id INTEGER NOT NULL,
            tag TEXT NOT NULL,
            PRIMARY KEY (memory_id, tag),
            FOREIGN KEY (memory_id) REFERENCES sm_memory(id) ON DELETE CASCADE,
            FOREIGN KEY (tag) REFERENCES sm_tags(tag) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_sm_memory_category ON sm_memory(category);
        CREATE INDEX IF NOT EXISTS idx_sm_memory_hash ON sm_memory(content_hash);
        CREATE INDEX IF NOT EXISTS idx_sm_memory_tags_tag ON sm_memory_tags(tag);
        """
    )


def _migration_v2(conn: sqlite3.Connection) -> None:
    """Additive context, approval, privacy, expiration, relationships, and history."""
    _ensure_column(conn, "sm_memory", "approval_json", "approval_json TEXT")
    _ensure_column(conn, "sm_memory", "privacy_json", "privacy_json TEXT")
    _ensure_column(conn, "sm_memory", "scope", "scope TEXT NOT NULL DEFAULT 'user'")
    _ensure_column(conn, "sm_memory", "project", "project TEXT")
    _ensure_column(conn, "sm_memory", "session_id", "session_id TEXT")
    _ensure_column(conn, "sm_memory", "pinned", "pinned INTEGER NOT NULL DEFAULT 0")
    _ensure_column(conn, "sm_memory", "retention_policy", "retention_policy TEXT NOT NULL DEFAULT 'ttl'")
    _ensure_column(conn, "sm_memory", "ttl_days", "ttl_days INTEGER")
    _ensure_column(conn, "sm_memory", "expires_at", "expires_at TEXT")
    _ensure_column(conn, "sm_memory", "source", "source TEXT NOT NULL DEFAULT 'user'")
    _ensure_column(conn, "sm_memory", "conversation_turn_count", "conversation_turn_count INTEGER")
    _ensure_column(conn, "sm_memory", "access_count", "access_count INTEGER NOT NULL DEFAULT 0")
    _ensure_column(conn, "sm_memory", "last_accessed_at", "last_accessed_at TEXT")
    _ensure_column(conn, "sm_memory", "revision", "revision INTEGER NOT NULL DEFAULT 1")
    _ensure_column(conn, "sm_memory", "quarantined", "quarantined INTEGER NOT NULL DEFAULT 0")

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sm_relationships (
            relationship_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id INTEGER NOT NULL,
            target_id INTEGER NOT NULL,
            relation_type TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE (source_id, target_id, relation_type),
            FOREIGN KEY (source_id) REFERENCES sm_memory(id) ON DELETE CASCADE,
            FOREIGN KEY (target_id) REFERENCES sm_memory(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS sm_history (
            history_id INTEGER PRIMARY KEY AUTOINCREMENT,
            memory_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            revision INTEGER NOT NULL,
            snapshot_json TEXT NOT NULL,
            actor TEXT NOT NULL DEFAULT 'user',
            message TEXT NOT NULL DEFAULT '',
            changed_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_sm_memory_scope ON sm_memory(scope, quarantined);
        CREATE INDEX IF NOT EXISTS idx_sm_memory_project ON sm_memory(project);
        CREATE INDEX IF NOT EXISTS idx_sm_memory_expires ON sm_memory(expires_at);
        CREATE INDEX IF NOT EXISTS idx_sm_memory_importance ON sm_memory(importance, pinned);
        CREATE INDEX IF NOT EXISTS idx_sm_relationships_source ON sm_relationships(source_id);
        CREATE INDEX IF NOT EXISTS idx_sm_relationships_target ON sm_relationships(target_id);
        CREATE INDEX IF NOT EXISTS idx_sm_history_memory ON sm_history(memory_id);
        """
    )

    # Legacy rows were created without explicit approval or privacy screening.
    # Preserve every row but quarantine them from retrieval until reviewed.
    legacy_rows = conn.execute(
        "SELECT id, title, content FROM sm_memory WHERE approval_json IS NULL OR TRIM(approval_json) = ''"
    ).fetchall()
    now = utc_now_iso()
    for row in legacy_rows:
        secrets, pii = screen_text(f"{row['title']} {row['content']}")
        approval = {
            "approved_by": "",
            "approved_at": now,
            "approved": False,
            "note": "Legacy v1 row — explicit user approval required before storage/retrieval.",
        }
        privacy = {
            "secrets_detected": bool(secrets),
            "sensitive_pii_detected": bool(pii),
            "pii_explicitly_allowed": False,
            "screening_note": "schema_v2_quarantine: legacy row not user-approved",
        }
        conn.execute(
            """
            UPDATE sm_memory
               SET approval_json = ?, privacy_json = ?, quarantined = 1
             WHERE id = ?
            """,
            (json.dumps(approval, ensure_ascii=False), json.dumps(privacy, ensure_ascii=False), row["id"]),
        )


MIGRATIONS: List[Migration] = [
    Migration(1, "initial_memory_schema", _migration_v1),
    Migration(2, "approval_privacy_context_expiration", _migration_v2),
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
        target = self.backup_dir / f"memory_pre_upgrade_v{from_version}_to_v{to_version}_{stamp}.db"
        dest = sqlite3.connect(str(target))
        try:
            conn.backup(dest)
        finally:
            dest.close()
        if self.on_backup is not None:
            self.on_backup(target)
        return target

    def migrate(self, conn: sqlite3.Connection) -> Dict[str, object]:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sm_schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
        applied_rows = conn.execute("SELECT version, name, applied_at FROM sm_schema_migrations ORDER BY version").fetchall()
        applied_versions = {int(r["version"]) for r in applied_rows}
        pending = [m for m in MIGRATIONS if m.version not in applied_versions]
        current_version = max(applied_versions) if applied_versions else 0
        backup_path: Optional[Path] = None
        if pending:
            existing_tables = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchone()[0]
            if existing_tables > 1 or applied_versions:
                backup_path = self._backup(conn, current_version, pending[-1].version)

        for migration in pending:
            migration.up(conn)
            conn.execute(
                "INSERT INTO sm_schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (migration.version, migration.name, utc_now_iso()),
            )
            conn.commit()
            if self.on_migration is not None:
                self.on_migration(migration.version, migration.name)

        applied_rows = conn.execute("SELECT version, name, applied_at FROM sm_schema_migrations ORDER BY version").fetchall()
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
        """Create/populate the lightweight FTS5 index when available; no-op otherwise."""
        try:
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS sm_memory_fts USING fts5(
                    memory_id UNINDEXED,
                    title,
                    content,
                    tags,
                    project,
                    category,
                    scope
                )
                """
            )
        except sqlite3.OperationalError:
            return False

        indexed = conn.execute("SELECT COUNT(*) FROM sm_memory_fts").fetchone()[0]
        total = conn.execute("SELECT COUNT(*) FROM sm_memory").fetchone()[0]
        if indexed < total:
            conn.execute("DELETE FROM sm_memory_fts")
            rows = conn.execute(
                """
                SELECT m.id, m.title, m.content, m.category, m.scope,
                       COALESCE(m.project, '') AS project,
                       COALESCE((SELECT GROUP_CONCAT(tag, ' ') FROM sm_memory_tags WHERE memory_id = m.id), '') AS tags
                FROM sm_memory m
                """
            ).fetchall()
            for row in rows:
                conn.execute(
                    """
                    INSERT INTO sm_memory_fts (memory_id, title, content, tags, project, category, scope)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (row["id"], row["title"], row["content"], row["tags"], row["project"], row["category"], row["scope"]),
                )
            conn.commit()
        return True
