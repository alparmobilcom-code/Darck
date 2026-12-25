"""
DARCK NEURAL CORE — Code Intelligence SQLite Storage (Phase 08)
Persists change proposals (with backup paths & diffs), immutable change reports,
restricted execution audit logs, and DARK EVOLUTION snapshots.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import ChangeProposal, ChangeReport, utc_now_iso


class CodeIntelligenceStorage:
    """Thread-safe SQLite store for Phase 08 Code Intelligence."""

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
                CREATE TABLE IF NOT EXISTS change_proposals (
                    proposal_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT NOT NULL,
                    original_sha256 TEXT NOT NULL,
                    proposed_sha256 TEXT NOT NULL,
                    unified_diff TEXT NOT NULL,
                    original_content TEXT NOT NULL,
                    proposed_content TEXT NOT NULL,
                    rationale TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    backup_path TEXT NOT NULL DEFAULT '',
                    approved_by TEXT NOT NULL DEFAULT '',
                    approved_at TEXT,
                    test_command TEXT NOT NULL DEFAULT '',
                    test_passed INTEGER,
                    test_output TEXT NOT NULL DEFAULT '',
                    rollback_recommended INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_cprop_status ON change_proposals(status);

                CREATE TABLE IF NOT EXISTS change_reports (
                    report_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    proposal_id INTEGER,
                    event_type TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    details_json TEXT NOT NULL DEFAULT '{}',
                    actor TEXT NOT NULL DEFAULT 'operator',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_crep_created ON change_reports(report_id DESC);

                CREATE TABLE IF NOT EXISTS execution_audit (
                    exec_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    command_json TEXT NOT NULL,
                    approved_by TEXT NOT NULL,
                    exit_code INTEGER,
                    timed_out INTEGER NOT NULL DEFAULT 0,
                    output_excerpt TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS evolution_snapshots (
                    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    summary_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------------- Proposals ----------------

    @staticmethod
    def _proposal_from_row(row: sqlite3.Row, include_content: bool = False) -> ChangeProposal:
        p = ChangeProposal(
            proposal_id=row["proposal_id"],
            file_path=row["file_path"],
            original_sha256=row["original_sha256"],
            proposed_sha256=row["proposed_sha256"],
            unified_diff=row["unified_diff"],
            rationale=row["rationale"],
            status=row["status"],
            backup_path=row["backup_path"],
            approved_by=row["approved_by"],
            approved_at=row["approved_at"],
            test_command=row["test_command"],
            test_passed=None if row["test_passed"] is None else bool(row["test_passed"]),
            test_output=row["test_output"],
            rollback_recommended=bool(row["rollback_recommended"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
        if include_content:
            p._original_content = row["original_content"]  # type: ignore[attr-defined]
            p._proposed_content = row["proposed_content"]  # type: ignore[attr-defined]
        return p

    def add_proposal(self, proposal: ChangeProposal, original_content: str, proposed_content: str) -> ChangeProposal:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO change_proposals(
                    file_path, original_sha256, proposed_sha256, unified_diff,
                    original_content, proposed_content, rationale, status, backup_path,
                    approved_by, approved_at, test_command, test_passed, test_output,
                    rollback_recommended, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    proposal.file_path, proposal.original_sha256, proposal.proposed_sha256,
                    proposal.unified_diff, original_content, proposed_content,
                    proposal.rationale, proposal.status, proposal.backup_path,
                    proposal.approved_by, proposal.approved_at, proposal.test_command,
                    None if proposal.test_passed is None else int(proposal.test_passed),
                    proposal.test_output, int(proposal.rollback_recommended),
                    proposal.created_at, proposal.updated_at,
                ),
            )
            proposal.proposal_id = int(cur.lastrowid)
        return proposal

    def get_proposal(self, proposal_id: int, include_content: bool = False) -> Optional[ChangeProposal]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM change_proposals WHERE proposal_id = ?", (proposal_id,)
            ).fetchone()
            return self._proposal_from_row(row, include_content=include_content) if row is not None else None

    def update_proposal(self, proposal_id: int, changes: Dict[str, Any]) -> Optional[ChangeProposal]:
        allowed = {
            "status", "backup_path", "approved_by", "approved_at",
            "test_command", "test_passed", "test_output", "rollback_recommended",
        }
        updates = {k: v for k, v in changes.items() if k in allowed}
        if not updates:
            return self.get_proposal(proposal_id)
        updates["updated_at"] = utc_now_iso()
        if "test_passed" in updates and updates["test_passed"] is not None:
            updates["test_passed"] = int(bool(updates["test_passed"]))
        if "rollback_recommended" in updates:
            updates["rollback_recommended"] = int(bool(updates["rollback_recommended"]))
        assignments = ", ".join(f"{k} = ?" for k in updates)
        with self._lock, self._conn:
            self._conn.execute(
                f"UPDATE change_proposals SET {assignments} WHERE proposal_id = ?",
                (*updates.values(), proposal_id),
            )
        return self.get_proposal(proposal_id)

    def list_proposals(self, limit: int = 50, status: Optional[str] = None) -> List[ChangeProposal]:
        where = " WHERE status = ?" if status else ""
        params = (status, limit) if status else (limit,)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM change_proposals{where} ORDER BY proposal_id DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._proposal_from_row(r) for r in rows]

    # ---------------- Change Reports ----------------

    def add_report(self, report: ChangeReport) -> ChangeReport:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO change_reports(proposal_id, event_type, summary, details_json, actor, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    report.proposal_id, report.event_type, report.summary,
                    json.dumps(report.details), report.actor, report.created_at,
                ),
            )
            report.report_id = int(cur.lastrowid)
        return report

    def list_reports(self, limit: int = 50) -> List[ChangeReport]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM change_reports ORDER BY report_id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            ChangeReport(
                report_id=r["report_id"],
                proposal_id=r["proposal_id"],
                event_type=r["event_type"],
                summary=r["summary"],
                details=json.loads(r["details_json"] or "{}"),
                actor=r["actor"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    # ---------------- Execution Audit ----------------

    def add_execution_audit(
        self, command: List[str], approved_by: str, exit_code: Optional[int],
        timed_out: bool, output_excerpt: str,
    ) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO execution_audit(command_json, approved_by, exit_code, timed_out, output_excerpt, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (json.dumps(command), approved_by, exit_code, int(timed_out), output_excerpt[:4000], utc_now_iso()),
            )
            return int(cur.lastrowid)

    def list_executions(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM execution_audit ORDER BY exec_id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                "exec_id": r["exec_id"],
                "command": json.loads(r["command_json"]),
                "approved_by": r["approved_by"],
                "exit_code": r["exit_code"],
                "timed_out": bool(r["timed_out"]),
                "output_excerpt": r["output_excerpt"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    # ---------------- DARK EVOLUTION Snapshots ----------------

    def add_evolution_snapshot(self, summary: Dict[str, Any]) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO evolution_snapshots(summary_json, created_at) VALUES (?, ?)",
                (json.dumps(summary), utc_now_iso()),
            )
            return int(cur.lastrowid)

    def list_evolution_snapshots(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM evolution_snapshots ORDER BY snapshot_id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                "snapshot_id": r["snapshot_id"],
                "summary": json.loads(r["summary_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            pending = self._conn.execute("SELECT COUNT(*) AS n FROM change_proposals WHERE status = 'pending'").fetchone()["n"]
            applied = self._conn.execute("SELECT COUNT(*) AS n FROM change_proposals WHERE status = 'applied'").fetchone()["n"]
            rolled_back = self._conn.execute("SELECT COUNT(*) AS n FROM change_proposals WHERE status = 'rolled_back'").fetchone()["n"]
            reports = self._conn.execute("SELECT COUNT(*) AS n FROM change_reports").fetchone()["n"]
            execs = self._conn.execute("SELECT COUNT(*) AS n FROM execution_audit").fetchone()["n"]
        return {
            "pending_proposals": pending,
            "applied_proposals": applied,
            "rolled_back_proposals": rolled_back,
            "change_reports": reports,
            "restricted_executions": execs,
        }
