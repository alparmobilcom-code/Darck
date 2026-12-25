"""
DARCK NEURAL CORE - Dark Shield Storage Manager (Phase 09)
WAL-compatible SQLite storage for security audit logs, guardrail policy
states, and live security statistics. Thread-safe via per-thread
connections, a global write lock, and SQLite busy_timeout so concurrent
writers never fail with "database is locked".
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import GuardrailPolicy, SecurityAuditEvent, utc_now_iso

_BUSY_TIMEOUT_MS = 5000


class DarkShieldStorage:
    """Thread-safe, WAL-enabled SQLite storage for Dark Shield security data."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._local = threading.local()
        self._conns_lock = threading.Lock()
        self._all_conns: List[sqlite3.Connection] = []
        self._init_db()

    # -- Connection handling (WAL compatible) -------------------------

    def _get_conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(str(self.db_path), timeout=10.0)
            conn.row_factory = sqlite3.Row
            # WAL mode: readers never block the writer and vice versa.
            conn.execute("PRAGMA journal_mode = WAL;")
            # Wait instead of failing instantly on writer contention.
            conn.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS};")
            # Recommended durability pairing for WAL (fast + crash-safe).
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA foreign_keys = ON;")
            self._local.conn = conn
            with self._conns_lock:
                self._all_conns.append(conn)
        return conn

    def wal_enabled(self) -> bool:
        """Return True when the database runs in WAL journal mode."""
        try:
            row = self._get_conn().execute("PRAGMA journal_mode;").fetchone()
            return bool(row) and str(row[0]).lower() == "wal"
        except sqlite3.Error:
            return False

    def checkpoint(self) -> None:
        """Best-effort WAL checkpoint so the main DB file is fully merged."""
        try:
            self._get_conn().execute("PRAGMA wal_checkpoint(PASSIVE);")
        except sqlite3.Error:
            pass

    def close(self) -> None:
        """Close every per-thread connection owned by this storage."""
        with self._conns_lock:
            conns = list(self._all_conns)
            self._all_conns.clear()
        for conn in conns:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        self._local = threading.local()

    def _init_db(self) -> None:
        with self._lock:
            conn = self._get_conn()
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS security_audit_logs (
                        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        event_type TEXT NOT NULL,
                        severity TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        details_json TEXT NOT NULL,
                        actor TEXT NOT NULL,
                        client_ip TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_severity ON security_audit_logs(severity);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_created ON security_audit_logs(created_at);")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS security_policies (
                        policy_id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        description TEXT NOT NULL,
                        enabled INTEGER NOT NULL,
                        severity TEXT NOT NULL,
                        category TEXT NOT NULL,
                        weight INTEGER NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    """
                )

    # -- Security audit log -------------------------------------------

    def log_event(self, event: SecurityAuditEvent) -> SecurityAuditEvent:
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    """
                    INSERT INTO security_audit_logs
                    (event_type, severity, summary, details_json, actor, client_ip, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        event.event_type,
                        event.severity,
                        event.summary,
                        json.dumps(event.details, ensure_ascii=False),
                        event.actor,
                        event.client_ip,
                        event.created_at or utc_now_iso(),
                    ),
                )
                event.event_id = cur.lastrowid
        return event

    def list_logs(
        self,
        severity: Optional[str] = None,
        event_type: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[SecurityAuditEvent]:
        with self._lock:
            conn = self._get_conn()
            clauses: List[str] = []
            params: List[Any] = []
            if severity and severity.lower() != "all":
                clauses.append("severity = ?")
                params.append(severity.lower())
            if event_type:
                clauses.append("event_type = ?")
                params.append(event_type)
            if search:
                clauses.append("(summary LIKE ? OR details_json LIKE ? OR actor LIKE ?)")
                pat = f"%{search}%"
                params.extend([pat, pat, pat])
            where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
            sql = f"""
                SELECT event_id, event_type, severity, summary, details_json, actor, client_ip, created_at
                FROM security_audit_logs
                {where_sql}
                ORDER BY event_id DESC
                LIMIT ? OFFSET ?;
            """
            params.extend([max(1, min(int(limit), 500)), max(0, int(offset))])
            results: List[SecurityAuditEvent] = []
            for row in conn.execute(sql, params).fetchall():
                try:
                    details = json.loads(row["details_json"])
                except Exception:
                    details = {}
                results.append(
                    SecurityAuditEvent(
                        event_id=row["event_id"],
                        event_type=row["event_type"],
                        severity=row["severity"],
                        summary=row["summary"],
                        details=details,
                        actor=row["actor"],
                        client_ip=row["client_ip"],
                        created_at=row["created_at"],
                    )
                )
        return results

    # -- Guardrail policies -------------------------------------------

    def upsert_policy(self, policy: GuardrailPolicy) -> GuardrailPolicy:
        with self._lock:
            conn = self._get_conn()
            with conn:
                conn.execute(
                    """
                    INSERT INTO security_policies
                    (policy_id, title, description, enabled, severity, category, weight, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(policy_id) DO UPDATE SET
                        title = excluded.title,
                        description = excluded.description,
                        enabled = excluded.enabled,
                        severity = excluded.severity,
                        category = excluded.category,
                        weight = excluded.weight,
                        updated_at = excluded.updated_at;
                    """,
                    (
                        policy.policy_id,
                        policy.title,
                        policy.description,
                        1 if policy.enabled else 0,
                        policy.severity,
                        policy.category,
                        policy.weight,
                        utc_now_iso(),
                    ),
                )
        return policy

    def get_policies(self) -> Dict[str, GuardrailPolicy]:
        with self._lock:
            conn = self._get_conn()
            cur = conn.execute(
                "SELECT policy_id, title, description, enabled, severity, category, weight FROM security_policies;"
            )
            policies: Dict[str, GuardrailPolicy] = {}
            for row in cur.fetchall():
                policies[row["policy_id"]] = GuardrailPolicy(
                    policy_id=row["policy_id"],
                    title=row["title"],
                    description=row["description"],
                    enabled=bool(row["enabled"]),
                    severity=row["severity"],
                    category=row["category"],
                    weight=row["weight"],
                )
        return policies

    def get_policy(self, policy_id: str) -> Optional[GuardrailPolicy]:
        return self.get_policies().get(policy_id)

    def set_policy_enabled(self, policy_id: str, enabled: bool) -> bool:
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    "UPDATE security_policies SET enabled = ?, updated_at = ? WHERE policy_id = ?;",
                    (1 if enabled else 0, utc_now_iso(), policy_id),
                )
                return cur.rowcount > 0

    # -- Statistics -----------------------------------------------------

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            total_logs = conn.execute("SELECT COUNT(*) FROM security_audit_logs;").fetchone()[0]
            high_sev = conn.execute("SELECT COUNT(*) FROM security_audit_logs WHERE severity = 'high';").fetchone()[0]
            med_sev = conn.execute("SELECT COUNT(*) FROM security_audit_logs WHERE severity = 'medium';").fetchone()[0]
            low_sev = conn.execute("SELECT COUNT(*) FROM security_audit_logs WHERE severity = 'low';").fetchone()[0]
            policy_count = conn.execute("SELECT COUNT(*) FROM security_policies;").fetchone()[0]
            active_policies = conn.execute("SELECT COUNT(*) FROM security_policies WHERE enabled = 1;").fetchone()[0]
            return {
                "total_audit_logs": total_logs,
                "high_severity_events": high_sev,
                "medium_severity_events": med_sev,
                "low_severity_events": low_sev,
                "total_policies": policy_count,
                "active_policies": active_policies,
            }