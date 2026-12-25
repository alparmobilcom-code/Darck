"""
DARCK NEURAL CORE — Ghost Agent Persistence (Phase 13)

SQLite storage for workflows, ordered steps, approval gates, file changes,
audit events and restricted-command executions. All access is serialized by a
re-entrant lock because workflows execute on background threads while the API
reads state concurrently.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .models import (
    APPROVAL_STATUS_VALUES,
    CHANGE_STATUS_VALUES,
    STEP_STATUS_VALUES,
    STATUS_VALUES,
    ExecutionRecord,
    FileChange,
    utc_now_iso,
)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS workflows (
    workflow_id TEXT PRIMARY KEY,
    request TEXT NOT NULL,
    classification TEXT NOT NULL,
    status TEXT NOT NULL,
    actor TEXT NOT NULL,
    options TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    error TEXT,
    final_report TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS steps (
    workflow_id TEXT NOT NULL,
    step_id TEXT NOT NULL,
    action TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    dependencies TEXT NOT NULL DEFAULT '[]',
    params TEXT NOT NULL DEFAULT '{}',
    requires_approval INTEGER NOT NULL DEFAULT 0,
    risk_level TEXT NOT NULL DEFAULT 'low',
    optional INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    result TEXT,
    error TEXT,
    approval_id TEXT,
    started_at TEXT,
    completed_at TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (workflow_id, step_id)
);

CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL,
    step_id TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    rationale TEXT NOT NULL,
    risk_level TEXT NOT NULL DEFAULT 'medium',
    status TEXT NOT NULL DEFAULT 'pending',
    payload TEXT NOT NULL DEFAULT '{}',
    requested_at TEXT NOT NULL,
    decided_at TEXT,
    decided_by TEXT,
    reason TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS changes (
    change_id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL,
    step_id TEXT NOT NULL,
    path TEXT NOT NULL,
    operation TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    backup_path TEXT,
    trash_path TEXT,
    original_sha256 TEXT,
    proposed_sha256 TEXT,
    unified_diff TEXT NOT NULL DEFAULT '',
    rationale TEXT NOT NULL DEFAULT '',
    original_content TEXT NOT NULL DEFAULT '',
    proposed_content TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    applied_at TEXT,
    rolled_back_at TEXT,
    rollback_available INTEGER NOT NULL DEFAULT 1,
    error TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_id TEXT NOT NULL,
    step_id TEXT,
    level TEXT NOT NULL DEFAULT 'info',
    event TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS executions (
    execution_id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL,
    step_id TEXT NOT NULL,
    action TEXT NOT NULL,
    ok INTEGER NOT NULL,
    command TEXT,
    exit_code INTEGER,
    output_excerpt TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_steps_workflow ON steps(workflow_id, status);
CREATE INDEX IF NOT EXISTS idx_approvals_workflow ON approvals(workflow_id, status);
CREATE INDEX IF NOT EXISTS idx_changes_workflow ON changes(workflow_id, status);
CREATE INDEX IF NOT EXISTS idx_events_workflow ON events(workflow_id, id);
CREATE INDEX IF NOT EXISTS idx_executions_workflow ON executions(workflow_id);
"""

_ALLOWED_WORKFLOW_FIELDS = {
    "status",
    "error",
    "final_report",
    "started_at",
    "finished_at",
    "updated_at",
    "actor",
}

_ALLOWED_STEP_FIELDS = {
    "status",
    "attempts",
    "result",
    "error",
    "approval_id",
    "started_at",
    "completed_at",
    "updated_at",
}

_ALLOWED_APPROVAL_FIELDS = {
    "status",
    "decided_at",
    "decided_by",
    "reason",
}

_ALLOWED_CHANGE_FIELDS = {
    "status",
    "backup_path",
    "trash_path",
    "applied_at",
    "rolled_back_at",
    "rollback_available",
    "error",
}


class GhostStorage:
    def __init__(
        self,
        db_path: Path | str,
        backup_dir: Optional[Path | str] = None,
        trash_dir: Optional[Path | str] = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.backup_dir = Path(backup_dir) if backup_dir else None
        self.trash_dir = Path(trash_dir) if trash_dir else None
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    # ------------------------------------------------------------ serialization

    @staticmethod
    def _dumps(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))

    @staticmethod
    def _loads(value: Optional[str], default: Any) -> Any:
        if value is None or value == "":
            return default
        try:
            return json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return default

    @staticmethod
    def _row_to_workflow(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "workflow_id": row["workflow_id"],
            "request": row["request"],
            "classification": json.loads(row["classification"]),
            "status": row["status"],
            "actor": row["actor"],
            "options": json.loads(row["options"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "error": row["error"],
            "final_report": row["final_report"] or "",
        }

    @staticmethod
    def _row_to_step(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "step_id": row["step_id"],
            "action": row["action"],
            "title": row["title"],
            "description": row["description"],
            "dependencies": json.loads(row["dependencies"] or "[]"),
            "params": json.loads(row["params"] or "{}"),
            "requires_approval": bool(row["requires_approval"]),
            "risk_level": row["risk_level"],
            "optional": bool(row["optional"]),
            "status": row["status"],
            "attempts": int(row["attempts"] or 0),
            "result": json.loads(row["result"]) if row["result"] else None,
            "error": row["error"],
            "approval_id": row["approval_id"],
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
        }

    @staticmethod
    def _row_to_approval(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "approval_id": row["approval_id"],
            "workflow_id": row["workflow_id"],
            "step_id": row["step_id"],
            "action": row["action"],
            "target": row["target"],
            "rationale": row["rationale"],
            "risk_level": row["risk_level"],
            "status": row["status"],
            "payload": json.loads(row["payload"] or "{}"),
            "requested_at": row["requested_at"],
            "decided_at": row["decided_at"],
            "decided_by": row["decided_by"],
            "reason": row["reason"] or "",
        }

    @staticmethod
    def _row_to_change(row: sqlite3.Row, include_content: bool = False) -> Dict[str, Any]:
        data = {
            "change_id": row["change_id"],
            "workflow_id": row["workflow_id"],
            "step_id": row["step_id"],
            "path": row["path"],
            "operation": row["operation"],
            "status": row["status"],
            "backup_path": row["backup_path"],
            "trash_path": row["trash_path"],
            "original_sha256": row["original_sha256"],
            "proposed_sha256": row["proposed_sha256"],
            "unified_diff": row["unified_diff"] or "",
            "rationale": row["rationale"] or "",
            "created_at": row["created_at"],
            "applied_at": row["applied_at"],
            "rolled_back_at": row["rolled_back_at"],
            "rollback_available": bool(row["rollback_available"]),
            "error": row["error"] or "",
        }
        if include_content:
            data["original_content"] = row["original_content"]
            data["proposed_content"] = row["proposed_content"]
        return data

    # --------------------------------------------------------------- workflows

    def create_workflow(self, workflow: Any) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                "INSERT INTO workflows (workflow_id, request, classification, status, actor, options, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    workflow.workflow_id,
                    workflow.request,
                    self._dumps(workflow.classification.to_dict()),
                    workflow.status,
                    workflow.actor,
                    self._dumps(workflow.options),
                    workflow.created_at or now,
                    now,
                ),
            )
            for step in workflow.steps:
                cur.execute(
                    "INSERT INTO steps (workflow_id, step_id, action, title, description, dependencies, "
                    "params, requires_approval, risk_level, optional, status, attempts, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?)",
                    (
                        workflow.workflow_id,
                        step.step_id,
                        step.action,
                        step.title,
                        step.description,
                        self._dumps(step.dependencies),
                        self._dumps(step.params),
                        1 if step.requires_approval else 0,
                        step.risk_level,
                        1 if step.optional else 0,
                        now,
                    ),
                )
            self._conn.commit()
        return self.get_workflow(workflow.workflow_id) or {}

    def get_workflow(self, workflow_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            cur = self._conn.cursor()
            row = cur.execute(
                "SELECT * FROM workflows WHERE workflow_id = ?", (workflow_id,)
            ).fetchone()
            if row is None:
                return None
            workflow = self._row_to_workflow(row)
            step_rows = cur.execute(
                "SELECT * FROM steps WHERE workflow_id = ? ORDER BY rowid", (workflow_id,)
            ).fetchall()
            workflow["steps"] = [self._row_to_step(r) for r in step_rows]
            workflow["approvals"] = [
                self._row_to_approval(r)
                for r in cur.execute(
                    "SELECT * FROM approvals WHERE workflow_id = ? ORDER BY requested_at",
                    (workflow_id,),
                ).fetchall()
            ]
            workflow["changes"] = [
                self._row_to_change(r, include_content=False)
                for r in cur.execute(
                    "SELECT * FROM changes WHERE workflow_id = ? ORDER BY created_at",
                    (workflow_id,),
                ).fetchall()
            ]
            workflow["events"] = [
                self._event_dict(r)
                for r in cur.execute(
                    "SELECT * FROM events WHERE workflow_id = ? ORDER BY id DESC LIMIT 300",
                    (workflow_id,),
                ).fetchall()
            ]
            workflow["executions"] = [
                self._execution_dict(r)
                for r in cur.execute(
                    "SELECT * FROM executions WHERE workflow_id = ? ORDER BY started_at DESC LIMIT 100",
                    (workflow_id,),
                ).fetchall()
            ]
            workflow["summary"] = self._summary_locked(workflow_id, cur)
            return workflow

    def list_workflows(self, limit: int = 50, status: Optional[str] = None) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self._lock:
            cur = self._conn.cursor()
            if status:
                rows = cur.execute(
                    "SELECT * FROM workflows WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = cur.execute(
                    "SELECT * FROM workflows ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
            result = []
            for row in rows:
                workflow = self._row_to_workflow(row)
                workflow["steps"] = []
                workflow["summary"] = self._summary_locked(workflow_id=row["workflow_id"], cur=cur)
                result.append(workflow)
            return result

    def update_workflow(self, workflow_id: str, **fields: Any) -> bool:
        clean = {k: v for k, v in fields.items() if k in _ALLOWED_WORKFLOW_FIELDS}
        if not clean:
            return False
        clean["updated_at"] = utc_now_iso()
        assignments = ", ".join(f"{k} = ?" for k in clean)
        values = list(clean.values()) + [workflow_id]
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(f"UPDATE workflows SET {assignments} WHERE workflow_id = ?", values)
            self._conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------------ steps

    def update_step(self, workflow_id: str, step_id: str, **fields: Any) -> bool:
        clean = {k: v for k, v in fields.items() if k in _ALLOWED_STEP_FIELDS}
        if not clean:
            return False
        if "result" in clean and isinstance(clean["result"], (dict, list)):
            clean["result"] = self._dumps(clean["result"])
        if "error" in clean and clean["error"] is not None:
            clean["error"] = str(clean["error"])
        clean["updated_at"] = utc_now_iso()
        assignments = ", ".join(f"{k} = ?" for k in clean)
        values = list(clean.values()) + [workflow_id, step_id]
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                f"UPDATE steps SET {assignments} WHERE workflow_id = ? AND step_id = ?",
                values,
            )
            self._conn.commit()
            return cur.rowcount > 0

    def get_step(self, workflow_id: str, step_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.cursor().execute(
                "SELECT * FROM steps WHERE workflow_id = ? AND step_id = ?",
                (workflow_id, step_id),
            ).fetchone()
            return self._row_to_step(row) if row else None

    # -------------------------------------------------------------- approvals

    def add_approval(self, approval: Any) -> Dict[str, Any]:
        with self._lock:
            self._conn.execute(
                "INSERT INTO approvals (approval_id, workflow_id, step_id, action, target, rationale, "
                "risk_level, status, payload, requested_at, decided_at, decided_by, reason) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    approval.approval_id,
                    approval.workflow_id,
                    approval.step_id,
                    approval.action,
                    approval.target,
                    approval.rationale,
                    approval.risk_level,
                    approval.status,
                    self._dumps(approval.payload),
                    approval.requested_at,
                    approval.decided_at,
                    approval.decided_by,
                    approval.reason,
                ),
            )
            self._conn.commit()
        return self.get_approval(approval.approval_id) or {}

    def get_approval(self, approval_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.cursor().execute(
                "SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)
            ).fetchone()
            return self._row_to_approval(row) if row else None

    def update_approval(self, approval_id: str, **fields: Any) -> bool:
        clean = {k: v for k, v in fields.items() if k in _ALLOWED_APPROVAL_FIELDS}
        if not clean:
            return False
        assignments = ", ".join(f"{k} = ?" for k in clean)
        values = list(clean.values()) + [approval_id]
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                f"UPDATE approvals SET {assignments} WHERE approval_id = ?", values
            )
            self._conn.commit()
            return cur.rowcount > 0

    def list_approvals(
        self,
        workflow_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self._lock:
            cur = self._conn.cursor()
            clauses: List[str] = []
            values: List[Any] = []
            if workflow_id:
                clauses.append("workflow_id = ?")
                values.append(workflow_id)
            if status:
                clauses.append("status = ?")
                values.append(status)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = cur.execute(
                f"SELECT * FROM approvals {where} ORDER BY requested_at DESC LIMIT ?",
                (*values, limit),
            ).fetchall()
            return [self._row_to_approval(r) for r in rows]

    def revoke_pending_approvals(self, workflow_id: str, reason: str) -> int:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                "UPDATE approvals SET status = 'revoked', decided_at = ?, decided_by = ?, reason = ? "
                "WHERE workflow_id = ? AND status = 'pending'",
                (utc_now_iso(), "system", reason, workflow_id),
            )
            changed = cur.rowcount
            self._conn.commit()
            return changed

    # ---------------------------------------------------------------- changes

    def add_change(self, change: FileChange) -> Dict[str, Any]:
        with self._lock:
            self._conn.execute(
                "INSERT INTO changes (change_id, workflow_id, step_id, path, operation, status, "
                "backup_path, trash_path, original_sha256, proposed_sha256, unified_diff, rationale, "
                "original_content, proposed_content, created_at, applied_at, rolled_back_at, "
                "rollback_available, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    change.change_id,
                    change.workflow_id,
                    change.step_id,
                    change.path,
                    change.operation,
                    change.status,
                    change.backup_path,
                    change.trash_path,
                    change.original_sha256,
                    change.proposed_sha256,
                    change.unified_diff,
                    change.rationale,
                    change.original_content,
                    change.proposed_content,
                    change.created_at,
                    change.applied_at,
                    change.rolled_back_at,
                    1 if change.rollback_available else 0,
                    change.error,
                ),
            )
            self._conn.commit()
        return self.get_change(change.change_id, include_content=False) or {}

    def get_change(self, change_id: str, include_content: bool = False) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.cursor().execute(
                "SELECT * FROM changes WHERE change_id = ?", (change_id,)
            ).fetchone()
            return self._row_to_change(row, include_content=include_content) if row else None

    def update_change(self, change_id: str, **fields: Any) -> bool:
        clean = {k: v for k, v in fields.items() if k in _ALLOWED_CHANGE_FIELDS}
        if not clean:
            return False
        if "rollback_available" in clean:
            clean["rollback_available"] = 1 if clean["rollback_available"] else 0
        assignments = ", ".join(f"{k} = ?" for k in clean)
        values = list(clean.values()) + [change_id]
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                f"UPDATE changes SET {assignments} WHERE change_id = ?", values
            )
            self._conn.commit()
            return cur.rowcount > 0

    def list_changes(self, workflow_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.cursor().execute(
                "SELECT * FROM changes WHERE workflow_id = ? ORDER BY created_at",
                (workflow_id,),
            ).fetchall()
            return [self._row_to_change(r, include_content=False) for r in rows]

    # ----------------------------------------------------------------- events

    def add_event(
        self,
        workflow_id: str,
        event: str,
        *,
        level: str = "info",
        message: str = "",
        details: Optional[Dict[str, Any]] = None,
        step_id: Optional[str] = None,
    ) -> int:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                "INSERT INTO events (workflow_id, step_id, level, event, message, details, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    workflow_id,
                    step_id,
                    level,
                    event,
                    message,
                    self._dumps(details or {}),
                    utc_now_iso(),
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def list_events(self, workflow_id: str, limit: int = 300) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        with self._lock:
            rows = self._conn.cursor().execute(
                "SELECT * FROM events WHERE workflow_id = ? ORDER BY id DESC LIMIT ?",
                (workflow_id, limit),
            ).fetchall()
            return [self._event_dict(r) for r in rows]

    @staticmethod
    def _event_dict(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "workflow_id": row["workflow_id"],
            "step_id": row["step_id"],
            "level": row["level"],
            "event": row["event"],
            "message": row["message"],
            "details": json.loads(row["details"] or "{}"),
            "created_at": row["created_at"],
        }

    # ------------------------------------------------------------- executions

    def add_execution(self, record: ExecutionRecord) -> Dict[str, Any]:
        with self._lock:
            self._conn.execute(
                "INSERT INTO executions (execution_id, workflow_id, step_id, action, ok, command, "
                "exit_code, output_excerpt, error, started_at, finished_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record.execution_id,
                    record.workflow_id,
                    record.step_id,
                    record.action,
                    1 if record.ok else 0,
                    json.dumps(record.command) if record.command else None,
                    record.exit_code,
                    record.output_excerpt,
                    record.error,
                    record.started_at,
                    record.finished_at,
                ),
            )
            self._conn.commit()
        return self.list_executions(record.workflow_id, limit=1)[0] if self.list_executions(record.workflow_id, limit=1) else {}

    def list_executions(self, workflow_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self._lock:
            rows = self._conn.cursor().execute(
                "SELECT * FROM executions WHERE workflow_id = ? ORDER BY started_at DESC LIMIT ?",
                (workflow_id, limit),
            ).fetchall()
            return [self._execution_dict(r) for r in rows]

    @staticmethod
    def _execution_dict(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "execution_id": row["execution_id"],
            "workflow_id": row["workflow_id"],
            "step_id": row["step_id"],
            "action": row["action"],
            "ok": bool(row["ok"]),
            "command": json.loads(row["command"]) if row["command"] else None,
            "exit_code": row["exit_code"],
            "output_excerpt": row["output_excerpt"] or "",
            "error": row["error"] or "",
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
        }

    # ----------------------------------------------------------------- stats

    def _summary_locked(self, workflow_id: str, cur: Optional[sqlite3.Cursor] = None) -> Dict[str, Any]:
        cur = cur or self._conn.cursor()
        status_row = cur.execute(
            "SELECT status FROM workflows WHERE workflow_id = ?", (workflow_id,)
        ).fetchone()
        status = status_row["status"] if status_row else "unknown"
        step_statuses = {
            row["status"]: int(row["count"])
            for row in cur.execute(
                "SELECT status, COUNT(*) AS count FROM steps WHERE workflow_id = ? GROUP BY status",
                (workflow_id,),
            ).fetchall()
        }
        approval_statuses = {
            row["status"]: int(row["count"])
            for row in cur.execute(
                "SELECT status, COUNT(*) AS count FROM approvals WHERE workflow_id = ? GROUP BY status",
                (workflow_id,),
            ).fetchall()
        }
        change_statuses = {
            row["status"]: int(row["count"])
            for row in cur.execute(
                "SELECT status, COUNT(*) AS count FROM changes WHERE workflow_id = ? GROUP BY status",
                (workflow_id,),
            ).fetchall()
        }
        return {
            "status": status,
            "step_counts": step_statuses,
            "approval_counts": approval_statuses,
            "change_counts": change_statuses,
            "pending_approvals": approval_statuses.get("pending", 0),
            "applied_changes": change_statuses.get("applied", 0),
        }

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            cur = self._conn.cursor()
            workflow_rows = cur.execute("SELECT status, COUNT(*) AS count FROM workflows GROUP BY status").fetchall()
            approval_rows = cur.execute(
                "SELECT status, COUNT(*) AS count FROM approvals GROUP BY status"
            ).fetchall()
            change_rows = cur.execute(
                "SELECT status, COUNT(*) AS count FROM changes GROUP BY status"
            ).fetchall()
            event_count = int(cur.execute("SELECT COUNT(*) AS c FROM events").fetchone()["c"])
            execution_count = int(cur.execute("SELECT COUNT(*) AS c FROM executions").fetchone()["c"])
        backups = 0
        trash = 0
        manifests = 0
        if self.backup_dir and Path(self.backup_dir).exists():
            backups = len(list(Path(self.backup_dir).rglob("*.bak")))
        if self.trash_dir and Path(self.trash_dir).exists():
            trash = len([p for p in Path(self.trash_dir).rglob("*") if p.is_file() and p.suffix == ".trash"])
            manifests = len(list((Path(self.trash_dir) / "_manifests").glob("*.json")))
        return {
            "workflows_total": sum(int(r["count"]) for r in workflow_rows),
            "workflows_by_status": {r["status"]: int(r["count"]) for r in workflow_rows},
            "approvals_by_status": {r["status"]: int(r["count"]) for r in approval_rows},
            "changes_by_status": {r["status"]: int(r["count"]) for r in change_rows},
            "pending_approvals": sum(
                int(r["count"]) for r in approval_rows if r["status"] == "pending"
            ),
            "applied_changes": sum(int(r["count"]) for r in change_rows if r["status"] == "applied"),
            "events": event_count,
            "executions": execution_count,
            "backup_files": backups,
            "trash_files": trash,
            "trash_manifests": manifests,
            "db_path": str(self.db_path),
        }