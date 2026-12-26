"""DARCK NEURAL CORE - Dark Autonomy (Phase 04)

Extends Ghost Agent and Task Scheduler with:
- Multi-step execution with dependency-ordered workflows
- Retry/recovery for failed steps
- Background task management via Task Scheduler
- Explicit approval gates for destructive or external commands
- No refactoring of existing modules
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import sqlite3

UTC = timezone.utc


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class AutonomyConfig:
    config_file: str = "config/dark_autonomy.json"
    db_path: str = "data/dark_autonomy.db"
    max_steps_per_workflow: int = 24
    max_step_retries: int = 3
    max_background_tasks: int = 50
    approval_required_for_destructive: bool = True
    approval_required_for_external: bool = True
    command_timeout_s: int = 30
    base_dir: str = ""

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.max_steps_per_workflow < 1:
            raise ValueError("max_steps_per_workflow must be >= 1")
        if self.max_step_retries < 0:
            raise ValueError("max_step_retries must be >= 0")
        if self.max_background_tasks < 1:
            raise ValueError("max_background_tasks must be >= 1")
        if self.command_timeout_s < 1:
            raise ValueError("command_timeout_s must be >= 1")

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "config_file": self.config_file,
            "db_path": self.db_path,
            "max_steps_per_workflow": self.max_steps_per_workflow,
            "max_step_retries": self.max_step_retries,
            "max_background_tasks": self.max_background_tasks,
            "approval_required_for_destructive": self.approval_required_for_destructive,
            "approval_required_for_external": self.approval_required_for_external,
            "command_timeout_s": self.command_timeout_s,
        }


def load_autonomy_config(config_path=None, base_dir=None) -> AutonomyConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = AutonomyConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.is_file():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            allowed = set(AutonomyConfig.__dataclass_fields__.keys())
            for k, v in payload.items():
                if k in allowed and k != "base_dir":
                    setattr(cfg, k, v)
            cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_autonomy_config(cfg: AutonomyConfig, config_path=None) -> Path:
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


class AutonomyStorage:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._init_schema()

    def _conn(self) -> sqlite3.Connection:
        if not getattr(self._local, "conn", None):
            conn = sqlite3.connect(str(self.db_path), timeout=10.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            self._local.conn = conn
        return self._local.conn

    def _init_schema(self) -> None:
        conn = self._conn()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS autonomy_workflows (
                id TEXT PRIMARY KEY,
                request TEXT NOT NULL,
                status TEXT NOT NULL,
                step_count INTEGER,
                completed_steps INTEGER,
                failed_steps INTEGER,
                retries_used INTEGER,
                approvals_required INTEGER,
                approvals_granted INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_autonomy_status ON autonomy_workflows(status);
            CREATE TABLE IF NOT EXISTS autonomy_steps (
                id TEXT PRIMARY KEY,
                workflow_id TEXT NOT NULL,
                step_id TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                attempts INTEGER DEFAULT 0,
                max_retries INTEGER DEFAULT 0,
                error TEXT,
                background_task_id TEXT,
                requires_approval INTEGER DEFAULT 0,
                approval_status TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_autonomy_steps_wf ON autonomy_steps(workflow_id);
            CREATE TABLE IF NOT EXISTS autonomy_background_tasks (
                id TEXT PRIMARY KEY,
                workflow_id TEXT,
                name TEXT NOT NULL,
                state TEXT NOT NULL,
                result TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_autonomy_bg_wf ON autonomy_background_tasks(workflow_id);
            CREATE TABLE IF NOT EXISTS autonomy_approvals (
                id TEXT PRIMARY KEY,
                workflow_id TEXT NOT NULL,
                step_id TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                actor TEXT,
                reason TEXT,
                requested_at TEXT NOT NULL,
                decided_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_autonomy_approvals_wf ON autonomy_approvals(workflow_id);
            """
        )
        conn.commit()

    def save_workflow(
        self,
        workflow_id,
        request,
        status,
        step_count,
        completed_steps,
        failed_steps,
        retries_used,
        approvals_required,
        approvals_granted,
    ):
        conn = self._conn()
        now = utc_now_iso()
        conn.execute(
            """INSERT OR REPLACE INTO autonomy_workflows
            (id, request, status, step_count, completed_steps, failed_steps, retries_used,
             approvals_required, approvals_granted, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM autonomy_workflows WHERE id = ?), ?), ?)""",
            (
                workflow_id,
                request,
                status,
                step_count,
                completed_steps,
                failed_steps,
                retries_used,
                approvals_required,
                approvals_granted,
                workflow_id,
                now,
                now,
            ),
        )
        conn.commit()

    def get_workflow(self, workflow_id):
        conn = self._conn()
        row = conn.execute("SELECT * FROM autonomy_workflows WHERE id = ?", (workflow_id,)).fetchone()
        if row is None:
            return None
        return dict(row)

    def list_workflows(self, limit=50, status=None):
        conn = self._conn()
        if status:
            rows = conn.execute(
                "SELECT * FROM autonomy_workflows WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM autonomy_workflows ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def save_step(
        self,
        step_id,
        workflow_id,
        action,
        status,
        attempts=0,
        max_retries=0,
        error=None,
        background_task_id=None,
        requires_approval=0,
        approval_status=None,
    ):
        conn = self._conn()
        now = utc_now_iso()
        conn.execute(
            """INSERT OR REPLACE INTO autonomy_steps
            (id, workflow_id, step_id, action, status, attempts, max_retries, error,
             background_task_id, requires_approval, approval_status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM autonomy_steps WHERE id = ?), ?), ?)""",
            (
                step_id,
                workflow_id,
                step_id,
                action,
                status,
                attempts,
                max_retries,
                error,
                background_task_id,
                requires_approval,
                approval_status,
                step_id,
                now,
                now,
            ),
        )
        conn.commit()

    def get_step(self, step_id):
        conn = self._conn()
        row = conn.execute("SELECT * FROM autonomy_steps WHERE id = ?", (step_id,)).fetchone()
        if row is None:
            return None
        return dict(row)

    def list_steps(self, workflow_id, limit=50):
        conn = self._conn()
        rows = conn.execute(
            "SELECT * FROM autonomy_steps WHERE workflow_id = ? ORDER BY created_at DESC LIMIT ?",
            (workflow_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def save_approval(self, approval_id, workflow_id, step_id, action, status="pending", actor=None, reason=None):
        conn = self._conn()
        now = utc_now_iso()
        conn.execute(
            """INSERT OR REPLACE INTO autonomy_approvals
            (id, workflow_id, step_id, action, status, actor, reason, requested_at, decided_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                approval_id,
                workflow_id,
                step_id,
                action,
                status,
                actor,
                reason,
                now,
                now if status in ("approved", "rejected") else None,
            ),
        )
        conn.commit()

    def get_approval(self, approval_id):
        conn = self._conn()
        row = conn.execute("SELECT * FROM autonomy_approvals WHERE id = ?", (approval_id,)).fetchone()
        if row is None:
            return None
        return dict(row)

    def save_background_task(self, task_id, workflow_id, name, state, result=None):
        conn = self._conn()
        now = utc_now_iso()
        conn.execute(
            """INSERT OR REPLACE INTO autonomy_background_tasks
            (id, workflow_id, name, state, result, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM autonomy_background_tasks WHERE id = ?), ?), ?)""",
            (task_id, workflow_id, name, state, json.dumps(result) if result else None, task_id, now, now),
        )
        conn.commit()

    def get_background_task(self, task_id):
        conn = self._conn()
        row = conn.execute("SELECT * FROM autonomy_background_tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        if d.get("result"):
            d["result"] = json.loads(d["result"])
        return d

    def close(self):
        conn = getattr(self._local, "conn", None)
        if conn:
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:
                pass
            conn.close()
            self._local.conn = None


class AutonomyService:
    def __init__(
        self,
        base_dir,
        config=None,
        storage=None,
        ghost_agent=None,
        scheduler=None,
        logger=None,
        event_bus=None,
    ):
        self.config = config or load_autonomy_config(base_dir=base_dir)
        self.config.base_dir = base_dir
        self.config.validate()
        self.base_dir = base_dir
        self.storage = storage or AutonomyStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.ghost_agent = ghost_agent
        self.scheduler = scheduler
        self.logger = logger
        self.event_bus = event_bus
        self._lock = threading.RLock()
        self._counter = 0

    def _log(self, level, msg, **ctx):
        if self.logger:
            self.logger.log(level, "dark_autonomy", msg, context=ctx)

    def _emit(self, topic, payload):
        if self.event_bus:
            try:
                self.event_bus.publish(topic, payload, source="dark_autonomy")
            except Exception:
                pass

    def close(self):
        if self._owns_storage and self.storage:
            self.storage.close()

    def status(self):
        return {
            "ok": True,
            "phase": "04",
            "display_name": "Dark Autonomy",
            "config": self.config.to_public_dict(),
            "ghost_agent_available": self.ghost_agent is not None,
            "scheduler_available": self.scheduler is not None,
            "scheduler_running": self.scheduler.is_running if self.scheduler else False,
        }

    # -- Multi-step execution ------------------------------------------------

    def create_workflow(self, request: str, actor: str = "user", context: Optional[Dict] = None) -> Dict[str, Any]:
        context = context or {}
        workflow_id = "auto_" + uuid.uuid4().hex[:12]
        self.storage.save_workflow(
            workflow_id,
            request,
            "planned",
            step_count=0,
            completed_steps=0,
            failed_steps=0,
            retries_used=0,
            approvals_required=0,
            approvals_granted=0,
        )
        self._log("INFO", "workflow_created", workflow_id=workflow_id, request=request)
        self._emit("autonomy.workflow_created", {"workflow_id": workflow_id, "request": request})
        return {
            "workflow_id": workflow_id,
            "request": request,
            "status": "planned",
            "actor": actor,
            "context": context,
        }

    def add_step(
        self,
        workflow_id: str,
        step_id: str,
        action: str,
        destructive: bool = False,
        external: bool = False,
        requires_approval: Optional[bool] = None,
        max_retries: Optional[int] = None,
    ) -> Dict[str, Any]:
        if requires_approval is None:
            requires_approval = destructive or external
        if max_retries is None:
            max_retries = self.config.max_step_retries
        self.storage.save_step(
            step_id=step_id,
            workflow_id=workflow_id,
            action=action,
            status="pending",
            attempts=0,
            max_retries=max_retries,
            error=None,
            background_task_id=None,
            requires_approval=int(bool(requires_approval)),
            approval_status="pending" if requires_approval else "none",
        )
        wf = self.storage.get_workflow(workflow_id)
        if wf:
            self.storage.save_workflow(
                workflow_id,
                wf["request"],
                wf["status"],
                wf["step_count"] + 1,
                wf["completed_steps"],
                wf["failed_steps"],
                wf["retries_used"],
                wf["approvals_required"] + (1 if requires_approval else 0),
                wf["approvals_granted"],
            )
        self._log("INFO", "step_added", workflow_id=workflow_id, step_id=step_id, action=action, requires_approval=requires_approval)
        return {
            "step_id": step_id,
            "workflow_id": workflow_id,
            "action": action,
            "status": "pending",
            "requires_approval": requires_approval,
            "destructive": destructive,
            "external": external,
            "max_retries": max_retries,
        }

    # -- Approval gates ------------------------------------------------------

    def request_approval(self, workflow_id: str, step_id: str, action: str, actor: str = "user") -> Dict[str, Any]:
        """Create an explicit approval gate for destructive/external commands."""
        step = self.storage.get_step(step_id)
        if step is None:
            return {"ok": False, "error": f"Step {step_id} not found."}
        approval_id = "appr_" + uuid.uuid4().hex[:12]
        self.storage.save_approval(
            approval_id,
            workflow_id,
            step_id,
            step["action"],
            status="pending",
            actor=actor,
        )
        self.storage.save_step(
            step_id,
            workflow_id,
            step["action"],
            "waiting_approval",
            attempts=step.get("attempts", 0),
            max_retries=step.get("max_retries", 0),
            error=step.get("error"),
            background_task_id=step.get("background_task_id"),
            requires_approval=1,
            approval_status="pending",
        )
        self._log("INFO", "approval_requested", workflow_id=workflow_id, step_id=step_id, action=action, actor=actor)
        self._emit("autonomy.approval_requested", {"workflow_id": workflow_id, "step_id": step_id, "approval_id": approval_id})
        return {
            "ok": True,
            "approval_id": approval_id,
            "step_id": step_id,
            "action": action,
            "status": "pending",
            "requires_approval": True,
        }

    def grant_approval(self, approval_id: str, actor: str = "user") -> Dict[str, Any]:
        return self._decide_approval(approval_id, "approved", actor)

    def reject_approval(self, approval_id: str, actor: str = "user", reason: str = "") -> Dict[str, Any]:
        return self._decide_approval(approval_id, "rejected", actor, reason=reason)

    def _decide_approval(self, approval_id: str, status: str, actor: str, reason: str = "") -> Dict[str, Any]:
        approval = self.storage.get_approval(approval_id)
        if approval is None:
            return {"ok": False, "error": f"Approval {approval_id} not found."}
        workflow_id = approval["workflow_id"]
        step_id = approval["step_id"]
        step = self.storage.get_step(step_id)
        if step is None:
            return {"ok": False, "error": f"Step {step_id} not found."}
        self.storage.save_approval(
            approval_id,
            workflow_id,
            step_id,
            step["action"],
            status=status,
            actor=actor,
            reason=reason,
        )
        self.storage.save_step(
            step_id,
            workflow_id,
            step["action"],
            step.get("status", "waiting_approval"),
            attempts=step.get("attempts", 0),
            max_retries=step.get("max_retries", 0),
            error=step.get("error"),
            background_task_id=step.get("background_task_id"),
            requires_approval=step.get("requires_approval", 1),
            approval_status=status,
        )
        wf = self.storage.get_workflow(workflow_id)
        if wf:
            granted = wf["approvals_granted"] + (1 if status == "approved" else 0)
            self.storage.save_workflow(
                workflow_id,
                wf["request"],
                wf["status"],
                wf["step_count"],
                wf["completed_steps"],
                wf["failed_steps"],
                wf["retries_used"],
                wf["approvals_required"],
                granted,
            )
        self._log("INFO", "approval_decided", approval_id=approval_id, status=status, actor=actor)
        return {"ok": True, "approval_id": approval_id, "status": status, "actor": actor, "reason": reason}

    # -- Retry / recovery ----------------------------------------------------

    def retry_step(self, workflow_id: str, step_id: str) -> Dict[str, Any]:
        step = self.storage.get_step(step_id)
        if step is None:
            return {"ok": False, "error": f"Step {step_id} not found."}
        attempts = step.get("attempts", 0)
        max_retries = step.get("max_retries", 0)
        if attempts > max_retries:
            return {"ok": False, "error": f"Step {step_id} has exceeded max retries ({max_retries})."}
        self.storage.save_step(
            step_id,
            workflow_id,
            step["action"],
            "retrying",
            attempts=attempts,
            max_retries=max_retries,
            error=None,
            background_task_id=step.get("background_task_id"),
            requires_approval=step.get("requires_approval", 0),
            approval_status=step.get("approval_status", "none"),
        )
        wf = self.storage.get_workflow(workflow_id)
        if wf:
            self.storage.save_workflow(
                workflow_id,
                wf["request"],
                wf["status"],
                wf["step_count"],
                wf["completed_steps"],
                wf["failed_steps"],
                wf["retries_used"] + 1,
                wf["approvals_required"],
                wf["approvals_granted"],
            )
        self._log("INFO", "step_retried", workflow_id=workflow_id, step_id=step_id, attempt=attempts + 1)
        return {"ok": True, "step_id": step_id, "status": "retrying", "attempt": attempts + 1}

    def fail_step(self, workflow_id: str, step_id: str, error: str) -> Dict[str, Any]:
        step = self.storage.get_step(step_id)
        if step is None:
            return {"ok": False, "error": f"Step {step_id} not found."}
        attempts = step.get("attempts", 0) + 1
        self.storage.save_step(
            step_id,
            workflow_id,
            step["action"],
            "failed",
            attempts=attempts,
            max_retries=step.get("max_retries", 0),
            error=error,
            background_task_id=step.get("background_task_id"),
            requires_approval=step.get("requires_approval", 0),
            approval_status=step.get("approval_status", "none"),
        )
        wf = self.storage.get_workflow(workflow_id)
        if wf:
            self.storage.save_workflow(
                workflow_id,
                wf["request"],
                wf["status"],
                wf["step_count"],
                wf["completed_steps"],
                wf["failed_steps"] + 1,
                wf["retries_used"],
                wf["approvals_required"],
                wf["approvals_granted"],
            )
        self._log("WARN", "step_failed", workflow_id=workflow_id, step_id=step_id, error=error)
        return {"ok": True, "step_id": step_id, "status": "failed", "error": error}

    def complete_step(self, workflow_id: str, step_id: str, result: Optional[Dict] = None) -> Dict[str, Any]:
        step = self.storage.get_step(step_id)
        if step is None:
            return {"ok": False, "error": f"Step {step_id} not found."}
        self.storage.save_step(
            step_id,
            workflow_id,
            step["action"],
            "completed",
            attempts=step.get("attempts", 0),
            max_retries=step.get("max_retries", 0),
            error=None,
            background_task_id=step.get("background_task_id"),
            requires_approval=step.get("requires_approval", 0),
            approval_status=step.get("approval_status", "none"),
        )
        wf = self.storage.get_workflow(workflow_id)
        if wf:
            self.storage.save_workflow(
                workflow_id,
                wf["request"],
                wf["status"],
                wf["step_count"],
                wf["completed_steps"] + 1,
                wf["failed_steps"],
                wf["retries_used"],
                wf["approvals_required"],
                wf["approvals_granted"],
            )
        self._log("INFO", "step_completed", workflow_id=workflow_id, step_id=step_id)
        return {"ok": True, "step_id": step_id, "status": "completed", "result": result or {}}

    # -- Background tasks ----------------------------------------------------

    def submit_background_task(
        self,
        name: str,
        fn: Callable[..., Any],
        workflow_id: Optional[str] = None,
        *args: Any,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        if self.scheduler is None:
            return {"ok": False, "error": "Task Scheduler is not available."}
        task_id = "bg_" + uuid.uuid4().hex[:12]
        self.storage.save_background_task(task_id, workflow_id, name, "submitted")
        try:
            scheduled_id = self.scheduler.submit(name=name, fn=fn, *args, **kwargs)
            self.storage.save_background_task(task_id, workflow_id, name, "running")
            self._log("INFO", "background_task_submitted", task_id=task_id, name=name, workflow_id=workflow_id)
            return {"ok": True, "task_id": task_id, "scheduled_id": scheduled_id, "name": name, "status": "running"}
        except Exception as exc:
            self.storage.save_background_task(task_id, workflow_id, name, "failed", result={"error": str(exc)})
            return {"ok": False, "error": str(exc)}

    def get_background_task(self, task_id: str):
        return self.storage.get_background_task(task_id)

    # -- Result retrieval ----------------------------------------------------

    def get_workflow(self, workflow_id: str):
        return self.storage.get_workflow(workflow_id)

    def list_workflows(self, limit=50, status=None):
        return self.storage.list_workflows(limit=limit, status=status)

    def get_step(self, step_id: str):
        return self.storage.get_step(step_id)

    def list_steps(self, workflow_id: str, limit=50):
        return self.storage.list_steps(workflow_id=workflow_id, limit=limit)


from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth


class DarkAutonomyModule(BaseModule):
    def __init__(self, config=None, service=None, dependencies=None):
        super().__init__(
            ModuleDescriptor(
                name="dark_autonomy",
                display_name="Dark Autonomy",
                category="autonomy",
                description="Extends Ghost Agent and Task Scheduler with multi-step execution, retry/recovery, background tasks, and explicit approval gates for destructive or external commands.",
                phase="04",
                implemented=True,
                dependencies=("structured_logger", "event_bus"),
                critical=False,
            )
        )
        self._config = config
        self._service = service
        self._owns_service = service is None
        self._dependencies = dependencies
        self._active = False

    @property
    def service(self):
        return self._service

    def start(self):
        if self._service is None:
            cfg = self._config or load_autonomy_config(self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = AutonomyService(
                base_dir=self.context.config.base_dir,
                config=cfg,
                ghost_agent=deps.get("ghost_agent"),
                scheduler=deps.get("scheduler"),
                logger=self.context.logger,
                event_bus=self.context.event_bus,
            )
            self._owns_service = True
        self._active = True

    def stop(self):
        self._active = False
        if self._service is not None and self._owns_service:
            self._service.close()
            self._service = None

    def health_check(self):
        if not self._active or self._service is None:
            return ModuleHealth(healthy=False, message="inactive")
        try:
            st = self._service.status()
            return ModuleHealth(healthy=bool(st.get("ok")), message="operational", details=st)
        except Exception as exc:
            return ModuleHealth(healthy=False, message=f"status error: {type(exc).__name__}")

    def status_details(self):
        return self._service.status() if self._service is not None else {}
