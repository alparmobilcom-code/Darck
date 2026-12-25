"""
DARCK NEURAL CORE — Dark Evolution SQLite Storage (Phase 10)
Persists scans, findings, proposals, isolated test runs, deployments/rollbacks,
change reports, development history and snapshots.

WAL-compatible SQLite with per-thread connections, a global write lock and
busy_timeout so concurrent readers/writers never fail with "database is locked".
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import EvolutionProposal, utc_now_iso

_BUSY_TIMEOUT_MS = 5000

_PROPOSAL_COLUMNS = (
    "file_path, category, finding_fingerprint, finding_code, patch_kind, "
    "original_sha256, proposed_sha256, unified_diff, original_content, proposed_content, "
    "rationale, explanation, status, backup_path, backup_sha256, approved_by, approved_at, "
    "test_code, test_file_path, test_passed, baseline_passed, last_test_run_id, "
    "comparison_json, deployed_by, deployed_at, rolled_back_by, rolled_back_at, "
    "created_by, created_at, updated_at"
)

_ALLOWED_PROPOSAL_UPDATES = {
    "status", "backup_path", "backup_sha256", "approved_by", "approved_at",
    "test_code", "test_file_path", "test_passed", "baseline_passed",
    "last_test_run_id", "comparison_json", "deployed_by", "deployed_at",
    "rolled_back_by", "rolled_back_at", "updated_at",
}


class DarkEvolutionStorage:
    """Thread-safe, WAL-enabled SQLite store for Phase 10 Dark Evolution."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._local = threading.local()
        self._conns_lock = threading.Lock()
        self._all_conns: List[sqlite3.Connection] = []
        self._init_db()

    # -- Connection handling -------------------------------------------------

    def _get_conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(str(self.db_path), timeout=10.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS};")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA foreign_keys = ON;")
            self._local.conn = conn
            with self._conns_lock:
                self._all_conns.append(conn)
        return conn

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
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS evolution_scans (
                        scan_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        summary_json TEXT NOT NULL,
                        actor TEXT NOT NULL DEFAULT 'dark_evolution',
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS evolution_findings (
                        finding_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        scan_id INTEGER NOT NULL,
                        fingerprint TEXT NOT NULL,
                        category TEXT NOT NULL,
                        code TEXT NOT NULL,
                        severity TEXT NOT NULL,
                        file_path TEXT NOT NULL,
                        line INTEGER NOT NULL DEFAULT 0,
                        message TEXT NOT NULL,
                        explanation TEXT NOT NULL,
                        suggestion TEXT NOT NULL,
                        auto_patchable INTEGER NOT NULL DEFAULT 0,
                        patch_kind TEXT NOT NULL DEFAULT '',
                        evidence_json TEXT NOT NULL DEFAULT '{}',
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_evo_find_scan ON evolution_findings(scan_id, category);
                    CREATE INDEX IF NOT EXISTS idx_evo_find_fp ON evolution_findings(scan_id, fingerprint);

                    CREATE TABLE IF NOT EXISTS evolution_proposals (
                        proposal_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        file_path TEXT NOT NULL,
                        category TEXT NOT NULL DEFAULT 'architecture',
                        finding_fingerprint TEXT NOT NULL DEFAULT '',
                        finding_code TEXT NOT NULL DEFAULT '',
                        patch_kind TEXT NOT NULL DEFAULT 'manual',
                        original_sha256 TEXT NOT NULL,
                        proposed_sha256 TEXT NOT NULL,
                        unified_diff TEXT NOT NULL,
                        original_content TEXT NOT NULL,
                        proposed_content TEXT NOT NULL,
                        rationale TEXT NOT NULL DEFAULT '',
                        explanation TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'pending',
                        backup_path TEXT NOT NULL DEFAULT '',
                        backup_sha256 TEXT NOT NULL DEFAULT '',
                        approved_by TEXT NOT NULL DEFAULT '',
                        approved_at TEXT,
                        test_code TEXT NOT NULL DEFAULT '',
                        test_file_path TEXT NOT NULL DEFAULT '',
                        test_passed INTEGER,
                        baseline_passed INTEGER,
                        last_test_run_id INTEGER,
                        comparison_json TEXT NOT NULL DEFAULT '{}',
                        deployed_by TEXT NOT NULL DEFAULT '',
                        deployed_at TEXT,
                        rolled_back_by TEXT NOT NULL DEFAULT '',
                        rolled_back_at TEXT,
                        created_by TEXT NOT NULL DEFAULT 'dark_evolution',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_evo_prop_status ON evolution_proposals(status);

                    CREATE TABLE IF NOT EXISTS evolution_test_runs (
                        run_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        proposal_id INTEGER NOT NULL,
                        baseline_passed INTEGER NOT NULL DEFAULT 0,
                        candidate_passed INTEGER NOT NULL DEFAULT 0,
                        exit_code INTEGER,
                        timed_out INTEGER NOT NULL DEFAULT 0,
                        duration_ms INTEGER NOT NULL DEFAULT 0,
                        output_excerpt TEXT NOT NULL DEFAULT '',
                        workspace_path TEXT NOT NULL DEFAULT '',
                        test_file TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_evo_runs_prop ON evolution_test_runs(proposal_id, run_id DESC);

                    CREATE TABLE IF NOT EXISTS evolution_deployments (
                        deployment_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        proposal_id INTEGER NOT NULL,
                        action TEXT NOT NULL,
                        actor TEXT NOT NULL,
                        file_path TEXT NOT NULL,
                        backup_path TEXT NOT NULL DEFAULT '',
                        before_sha256 TEXT NOT NULL DEFAULT '',
                        after_sha256 TEXT NOT NULL DEFAULT '',
                        note TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_evo_dep_prop ON evolution_deployments(proposal_id, deployment_id DESC);

                    CREATE TABLE IF NOT EXISTS evolution_change_reports (
                        report_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        proposal_id INTEGER,
                        event_type TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        details_json TEXT NOT NULL DEFAULT '{}',
                        actor TEXT NOT NULL DEFAULT 'operator',
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_evo_rep_prop ON evolution_change_reports(proposal_id, report_id DESC);

                    CREATE TABLE IF NOT EXISTS evolution_history (
                        history_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        event_type TEXT NOT NULL,
                        proposal_id INTEGER,
                        finding_fingerprint TEXT NOT NULL DEFAULT '',
                        summary TEXT NOT NULL,
                        details_json TEXT NOT NULL DEFAULT '{}',
                        actor TEXT NOT NULL DEFAULT 'operator',
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_evo_hist_created ON evolution_history(history_id DESC);

                    CREATE TABLE IF NOT EXISTS evolution_snapshots (
                        snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        scan_id INTEGER,
                        summary_json TEXT NOT NULL,
                        actor TEXT NOT NULL DEFAULT 'operator',
                        created_at TEXT NOT NULL
                    );
                    """
                )

    # -- Scans & findings -----------------------------------------------------

    def add_scan(self, summary: Dict[str, Any], actor: str = "dark_evolution") -> int:
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    "INSERT INTO evolution_scans(summary_json, actor, created_at) VALUES (?, ?, ?)",
                    (json.dumps(summary, ensure_ascii=False), actor, utc_now_iso()),
                )
                return int(cur.lastrowid)

    @staticmethod
    def _scan_from_row(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "scan_id": row["scan_id"],
            "summary": json.loads(row["summary_json"] or "{}"),
            "actor": row["actor"],
            "created_at": row["created_at"],
        }

    def get_scan(self, scan_id: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM evolution_scans WHERE scan_id = ?", (scan_id,)
            ).fetchone()
            return self._scan_from_row(row) if row is not None else None

    def latest_scan(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM evolution_scans ORDER BY scan_id DESC LIMIT 1"
            ).fetchone()
            return self._scan_from_row(row) if row is not None else None

    def list_scans(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._get_conn().execute(
                "SELECT * FROM evolution_scans ORDER BY scan_id DESC LIMIT ?",
                (max(1, min(int(limit), 200)),),
            ).fetchall()
        return [self._scan_from_row(r) for r in rows]

    def add_findings(self, scan_id: int, findings: List[Dict[str, Any]]) -> int:
        now = utc_now_iso()
        count = 0
        with self._lock:
            conn = self._get_conn()
            with conn:
                for f in findings:
                    conn.execute(
                        """
                        INSERT INTO evolution_findings(
                            scan_id, fingerprint, category, code, severity, file_path, line,
                            message, explanation, suggestion, auto_patchable, patch_kind,
                            evidence_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            scan_id,
                            f.get("fingerprint", ""),
                            f.get("category", "architecture"),
                            f.get("code", ""),
                            f.get("severity", "info"),
                            f.get("file_path", ""),
                            int(f.get("line", 0) or 0),
                            f.get("message", ""),
                            f.get("explanation", ""),
                            f.get("suggestion", ""),
                            1 if f.get("auto_patchable") else 0,
                            f.get("patch_kind", "") or "",
                            json.dumps(f.get("evidence", {}) or {}, ensure_ascii=False),
                            now,
                        ),
                    )
                    count += 1
        return count

    @staticmethod
    def _finding_from_row(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "finding_id": row["finding_id"],
            "scan_id": row["scan_id"],
            "fingerprint": row["fingerprint"],
            "category": row["category"],
            "code": row["code"],
            "severity": row["severity"],
            "file_path": row["file_path"],
            "line": row["line"],
            "message": row["message"],
            "explanation": row["explanation"],
            "suggestion": row["suggestion"],
            "auto_patchable": bool(row["auto_patchable"]),
            "patch_kind": row["patch_kind"],
            "evidence": json.loads(row["evidence_json"] or "{}"),
            "created_at": row["created_at"],
        }

    def list_findings(
        self,
        scan_id: int,
        category: Optional[str] = None,
        severity: Optional[str] = None,
        file_path: Optional[str] = None,
        auto_patchable: Optional[bool] = None,
        limit: int = 500,
    ) -> List[Dict[str, Any]]:
        clauses = ["scan_id = ?"]
        params: List[Any] = [scan_id]
        if category:
            clauses.append("category = ?")
            params.append(category)
        if severity:
            clauses.append("severity = ?")
            params.append(severity)
        if file_path:
            clauses.append("file_path LIKE ?")
            params.append(f"%{file_path}%")
        if auto_patchable is not None:
            clauses.append("auto_patchable = ?")
            params.append(1 if auto_patchable else 0)
        sql = (
            "SELECT * FROM evolution_findings WHERE "
            + " AND ".join(clauses)
            + " ORDER BY finding_id ASC LIMIT ?"
        )
        params.append(max(1, min(int(limit), 2000)))
        with self._lock:
            rows = self._get_conn().execute(sql, params).fetchall()
        return [self._finding_from_row(r) for r in rows]

    def get_finding(self, scan_id: int, fingerprint: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM evolution_findings WHERE scan_id = ? AND fingerprint = ? LIMIT 1",
                (scan_id, fingerprint),
            ).fetchone()
            return self._finding_from_row(row) if row is not None else None

    # -- Proposals -------------------------------------------------------------

    @staticmethod
    def _proposal_from_row(row: sqlite3.Row, include_content: bool = False) -> EvolutionProposal:
        def _opt_bool(val: Any) -> Optional[bool]:
            return None if val is None else bool(val)

        p = EvolutionProposal(
            proposal_id=row["proposal_id"],
            file_path=row["file_path"],
            category=row["category"],
            finding_fingerprint=row["finding_fingerprint"],
            finding_code=row["finding_code"],
            patch_kind=row["patch_kind"],
            original_sha256=row["original_sha256"],
            proposed_sha256=row["proposed_sha256"],
            unified_diff=row["unified_diff"],
            rationale=row["rationale"],
            explanation=row["explanation"],
            status=row["status"],
            backup_path=row["backup_path"],
            backup_sha256=row["backup_sha256"],
            approved_by=row["approved_by"],
            approved_at=row["approved_at"],
            test_code=row["test_code"],
            test_file_path=row["test_file_path"],
            test_passed=_opt_bool(row["test_passed"]),
            baseline_passed=_opt_bool(row["baseline_passed"]),
            last_test_run_id=row["last_test_run_id"],
            comparison=json.loads(row["comparison_json"] or "{}"),
            deployed_by=row["deployed_by"],
            deployed_at=row["deployed_at"],
            rolled_back_by=row["rolled_back_by"],
            rolled_back_at=row["rolled_back_at"],
            created_by=row["created_by"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
        if include_content:
            p._original_content = row["original_content"]  # type: ignore[attr-defined]
            p._proposed_content = row["proposed_content"]  # type: ignore[attr-defined]
        return p

    def add_proposal(self, proposal: EvolutionProposal, original_content: str, proposed_content: str) -> EvolutionProposal:
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    f"INSERT INTO evolution_proposals({_PROPOSAL_COLUMNS}) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        proposal.file_path, proposal.category, proposal.finding_fingerprint,
                        proposal.finding_code, proposal.patch_kind, proposal.original_sha256,
                        proposal.proposed_sha256, proposal.unified_diff, original_content,
                        proposed_content, proposal.rationale, proposal.explanation, proposal.status,
                        proposal.backup_path, proposal.backup_sha256, proposal.approved_by,
                        proposal.approved_at, proposal.test_code, proposal.test_file_path,
                        None if proposal.test_passed is None else int(proposal.test_passed),
                        None if proposal.baseline_passed is None else int(proposal.baseline_passed),
                        proposal.last_test_run_id,
                        json.dumps(proposal.comparison or {}, ensure_ascii=False),
                        proposal.deployed_by, proposal.deployed_at, proposal.rolled_back_by,
                        proposal.rolled_back_at, proposal.created_by, proposal.created_at,
                        proposal.updated_at,
                    ),
                )
                proposal.proposal_id = int(cur.lastrowid)
        return proposal

    def get_proposal(self, proposal_id: int, include_content: bool = False) -> Optional[EvolutionProposal]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM evolution_proposals WHERE proposal_id = ?", (proposal_id,)
            ).fetchone()
            return self._proposal_from_row(row, include_content=include_content) if row is not None else None

    def update_proposal(self, proposal_id: int, changes: Dict[str, Any]) -> Optional[EvolutionProposal]:
        updates = {k: v for k, v in changes.items() if k in _ALLOWED_PROPOSAL_UPDATES}
        if not updates:
            return self.get_proposal(proposal_id)
        if "comparison" in changes and "comparison_json" not in updates:
            updates["comparison_json"] = json.dumps(changes["comparison"] or {}, ensure_ascii=False)
        for bool_key in ("test_passed", "baseline_passed"):
            if bool_key in updates and updates[bool_key] is not None:
                updates[bool_key] = int(bool(updates[bool_key]))
        updates["updated_at"] = utc_now_iso()
        assignments = ", ".join(f"{k} = ?" for k in updates)
        with self._lock:
            conn = self._get_conn()
            with conn:
                conn.execute(
                    f"UPDATE evolution_proposals SET {assignments} WHERE proposal_id = ?",
                    (*updates.values(), proposal_id),
                )
        return self.get_proposal(proposal_id)

    def list_proposals(
        self,
        limit: int = 50,
        status: Optional[str] = None,
        category: Optional[str] = None,
    ) -> List[EvolutionProposal]:
        clauses: List[str] = []
        params: List[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(status)
        if category:
            clauses.append("category = ?")
            params.append(category)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(max(1, min(int(limit), 500)))
        with self._lock:
            rows = self._get_conn().execute(
                f"SELECT * FROM evolution_proposals{where} ORDER BY proposal_id DESC LIMIT ?", params
            ).fetchall()
        return [self._proposal_from_row(r) for r in rows]

    # -- Isolated test runs ----------------------------------------------------

    def add_test_run(
        self,
        proposal_id: int,
        baseline_passed: bool,
        candidate_passed: bool,
        exit_code: Optional[int],
        timed_out: bool,
        duration_ms: int,
        output_excerpt: str,
        workspace_path: str = "",
        test_file: str = "",
    ) -> int:
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    """
                    INSERT INTO evolution_test_runs(
                        proposal_id, baseline_passed, candidate_passed, exit_code, timed_out,
                        duration_ms, output_excerpt, workspace_path, test_file, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        proposal_id, int(bool(baseline_passed)), int(bool(candidate_passed)),
                        exit_code, int(bool(timed_out)), int(duration_ms),
                        output_excerpt[:8000], workspace_path, test_file, utc_now_iso(),
                    ),
                )
                return int(cur.lastrowid)

    @staticmethod
    def _test_run_from_row(row: sqlite3.Row, include_output: bool = True) -> Dict[str, Any]:
        data = {
            "run_id": row["run_id"],
            "proposal_id": row["proposal_id"],
            "baseline_passed": bool(row["baseline_passed"]),
            "candidate_passed": bool(row["candidate_passed"]),
            "exit_code": row["exit_code"],
            "timed_out": bool(row["timed_out"]),
            "duration_ms": row["duration_ms"],
            "workspace_path": row["workspace_path"],
            "test_file": row["test_file"],
            "created_at": row["created_at"],
        }
        if include_output:
            data["output_excerpt"] = row["output_excerpt"]
        return data

    def get_test_run(self, run_id: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM evolution_test_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            return self._test_run_from_row(row) if row is not None else None

    def list_test_runs(self, proposal_id: Optional[int] = None, limit: int = 20) -> List[Dict[str, Any]]:
        where = " WHERE proposal_id = ?" if proposal_id is not None else ""
        params: List[Any] = [proposal_id] if proposal_id is not None else []
        params.append(max(1, min(int(limit), 200)))
        with self._lock:
            rows = self._get_conn().execute(
                f"SELECT * FROM evolution_test_runs{where} ORDER BY run_id DESC LIMIT ?", params
            ).fetchall()
        return [self._test_run_from_row(r) for r in rows]

    # -- Deployments / rollbacks ----------------------------------------------

    def add_deployment(
        self,
        proposal_id: int,
        action: str,
        actor: str,
        file_path: str,
        backup_path: str,
        before_sha256: str,
        after_sha256: str,
        note: str = "",
    ) -> int:
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    """
                    INSERT INTO evolution_deployments(
                        proposal_id, action, actor, file_path, backup_path,
                        before_sha256, after_sha256, note, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        proposal_id, action, actor, file_path, backup_path,
                        before_sha256, after_sha256, note[:500], utc_now_iso(),
                    ),
                )
                return int(cur.lastrowid)

    def list_deployments(self, proposal_id: Optional[int] = None, limit: int = 50) -> List[Dict[str, Any]]:
        where = " WHERE proposal_id = ?" if proposal_id is not None else ""
        params: List[Any] = [proposal_id] if proposal_id is not None else []
        params.append(max(1, min(int(limit), 200)))
        with self._lock:
            rows = self._get_conn().execute(
                f"SELECT * FROM evolution_deployments{where} ORDER BY deployment_id DESC LIMIT ?", params
            ).fetchall()
        return [
            {
                "deployment_id": r["deployment_id"],
                "proposal_id": r["proposal_id"],
                "action": r["action"],
                "actor": r["actor"],
                "file_path": r["file_path"],
                "backup_path": r["backup_path"],
                "before_sha256": r["before_sha256"],
                "after_sha256": r["after_sha256"],
                "note": r["note"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    # -- Change reports ---------------------------------------------------------

    def add_report(
        self,
        proposal_id: Optional[int],
        event_type: str,
        summary: str,
        details: Optional[Dict[str, Any]] = None,
        actor: str = "operator",
    ) -> int:
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    """
                    INSERT INTO evolution_change_reports(proposal_id, event_type, summary, details_json, actor, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        proposal_id, event_type, summary,
                        json.dumps(details or {}, ensure_ascii=False),
                        actor or "operator", utc_now_iso(),
                    ),
                )
                return int(cur.lastrowid)

    def list_reports(self, proposal_id: Optional[int] = None, limit: int = 100) -> List[Dict[str, Any]]:
        where = " WHERE proposal_id = ?" if proposal_id is not None else ""
        params: List[Any] = [proposal_id] if proposal_id is not None else []
        params.append(max(1, min(int(limit), 500)))
        with self._lock:
            rows = self._get_conn().execute(
                f"SELECT * FROM evolution_change_reports{where} ORDER BY report_id DESC LIMIT ?", params
            ).fetchall()
        return [
            {
                "report_id": r["report_id"],
                "proposal_id": r["proposal_id"],
                "event_type": r["event_type"],
                "summary": r["summary"],
                "details": json.loads(r["details_json"] or "{}"),
                "actor": r["actor"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    # -- Development history -----------------------------------------------------

    def add_history(
        self,
        event_type: str,
        summary: str,
        details: Optional[Dict[str, Any]] = None,
        actor: str = "operator",
        proposal_id: Optional[int] = None,
        finding_fingerprint: str = "",
    ) -> int:
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    """
                    INSERT INTO evolution_history(
                        event_type, proposal_id, finding_fingerprint, summary, details_json, actor, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event_type, proposal_id, finding_fingerprint or "", summary,
                        json.dumps(details or {}, ensure_ascii=False),
                        actor or "operator", utc_now_iso(),
                    ),
                )
                return int(cur.lastrowid)

    def list_history(
        self,
        limit: int = 200,
        event_type: Optional[str] = None,
        proposal_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)
        if proposal_id is not None:
            clauses.append("proposal_id = ?")
            params.append(proposal_id)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(max(1, min(int(limit), 1000)))
        with self._lock:
            rows = self._get_conn().execute(
                f"SELECT * FROM evolution_history{where} ORDER BY history_id DESC LIMIT ?", params
            ).fetchall()
        return [
            {
                "history_id": r["history_id"],
                "event_type": r["event_type"],
                "proposal_id": r["proposal_id"],
                "finding_fingerprint": r["finding_fingerprint"],
                "summary": r["summary"],
                "details": json.loads(r["details_json"] or "{}"),
                "actor": r["actor"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    # -- Snapshots ----------------------------------------------------------------

    def add_snapshot(self, scan_id: Optional[int], summary: Dict[str, Any], actor: str = "operator") -> int:
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    "INSERT INTO evolution_snapshots(scan_id, summary_json, actor, created_at) VALUES (?, ?, ?, ?)",
                    (scan_id, json.dumps(summary, ensure_ascii=False), actor or "operator", utc_now_iso()),
                )
                return int(cur.lastrowid)

    def list_snapshots(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._get_conn().execute(
                "SELECT * FROM evolution_snapshots ORDER BY snapshot_id DESC LIMIT ?",
                (max(1, min(int(limit), 200)),),
            ).fetchall()
        return [
            {
                "snapshot_id": r["snapshot_id"],
                "scan_id": r["scan_id"],
                "summary": json.loads(r["summary_json"] or "{}"),
                "actor": r["actor"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def latest_snapshot(self) -> Optional[Dict[str, Any]]:
        snaps = self.list_snapshots(limit=1)
        return snaps[0] if snaps else None

    # -- Statistics ----------------------------------------------------------------

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()

            def count(sql: str, params: tuple = ()) -> int:
                row = conn.execute(sql, params).fetchone()
                return int(row[0]) if row is not None else 0

            latest = conn.execute("SELECT * FROM evolution_scans ORDER BY scan_id DESC LIMIT 1").fetchone()
            latest_scan_id = latest["scan_id"] if latest is not None else None
            findings_total = 0
            by_category = {"bug": 0, "performance": 0, "architecture": 0}
            by_severity = {"error": 0, "warning": 0, "info": 0}
            auto_patchable = 0
            if latest_scan_id is not None:
                for row in conn.execute(
                    "SELECT category, severity, auto_patchable, COUNT(*) AS n "
                    "FROM evolution_findings WHERE scan_id = ? GROUP BY category, severity, auto_patchable",
                    (latest_scan_id,),
                ).fetchall():
                    n = int(row["n"])
                    findings_total += n
                    if row["category"] in by_category:
                        by_category[row["category"]] += n
                    if row["severity"] in by_severity:
                        by_severity[row["severity"]] += n
                    if row["auto_patchable"]:
                        auto_patchable += n

            return {
                "total_scans": count("SELECT COUNT(*) FROM evolution_scans"),
                "latest_scan_id": latest_scan_id,
                "findings_latest_total": findings_total,
                "findings_latest_by_category": by_category,
                "findings_latest_by_severity": by_severity,
                "findings_latest_auto_patchable": auto_patchable,
                "proposals_total": count("SELECT COUNT(*) FROM evolution_proposals"),
                "pending_proposals": count("SELECT COUNT(*) FROM evolution_proposals WHERE status = 'pending'"),
                "approved_proposals": count("SELECT COUNT(*) FROM evolution_proposals WHERE status = 'approved'"),
                "passed_proposals": count("SELECT COUNT(*) FROM evolution_proposals WHERE status = 'tests_passed'"),
                "failed_proposals": count("SELECT COUNT(*) FROM evolution_proposals WHERE status = 'tests_failed'"),
                "deployed_proposals": count("SELECT COUNT(*) FROM evolution_proposals WHERE status = 'deployed'"),
                "rolled_back_proposals": count("SELECT COUNT(*) FROM evolution_proposals WHERE status = 'rolled_back'"),
                "rejected_proposals": count("SELECT COUNT(*) FROM evolution_proposals WHERE status = 'rejected'"),
                "test_runs": count("SELECT COUNT(*) FROM evolution_test_runs"),
                "deployments": count("SELECT COUNT(*) FROM evolution_deployments WHERE action = 'deploy'"),
                "rollbacks": count("SELECT COUNT(*) FROM evolution_deployments WHERE action = 'rollback'"),
                "change_reports": count("SELECT COUNT(*) FROM evolution_change_reports"),
                "history_entries": count("SELECT COUNT(*) FROM evolution_history"),
                "snapshots": count("SELECT COUNT(*) FROM evolution_snapshots"),
            }
