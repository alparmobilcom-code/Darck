"""
DARCK NEURAL CORE — Ghost Agent Data Models & Configuration (Phase 13)

The Ghost Agent is a supervised, workflow-based digital agent. It interprets a
request, decomposes it into dependency-ordered steps, gathers context through the
existing Code Intelligence / Web Hunter / Deep Reader subsystems, and only ever
prepares or applies file changes behind an explicit approval gate.

Safety model:
- Read-only discovery/analysis runs automatically.
- Creation, modification, deletion, commands and system changes require approval.
- Every existing-file modification is backed up before anything is written.
- Deletions move files to a reversible trash journal instead of permanent purge.
- Downloaded code is never executed; web content is treated as untrusted data.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

STATUS_VALUES = (
    "draft",
    "ready",
    "waiting_approval",
    "running",
    "paused",
    "stopped",
    "completed",
    "failed",
    "blocked",
    "revoked",
)

STEP_STATUS_VALUES = (
    "pending",
    "running",
    "retrying",
    "waiting_approval",
    "succeeded",
    "failed",
    "stopped",
    "skipped",
    "blocked",
)

APPROVAL_STATUS_VALUES = ("pending", "approved", "rejected", "revoked", "expired")

CHANGE_STATUS_VALUES = ("pending", "approved", "rejected", "applied", "rolled_back", "failed")

RISK_LEVELS = ("low", "medium", "high", "critical")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _as_list(value: Any, default: Optional[List[str]] = None) -> List[str]:
    if value is None:
        return list(default or [])
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return list(default or [])


@dataclass
class GhostConfig:
    """Configuration and hard safety limits for the Ghost Agent."""

    base_dir: str = field(default_factory=lambda: str(Path(__file__).resolve().parent.parent))
    db_path: str = "data/ghost_agent/ghost.db"
    backup_dir: str = "data/ghost_agent/backups"
    trash_dir: str = "data/ghost_agent/trash"
    inbox_dir: str = "data/ghost_agent/inbox"

    max_file_bytes: int = 2 * 1024 * 1024
    max_total_read_chars: int = 200_000
    max_files_per_task: int = 20
    max_web_results: int = 8
    max_steps: int = 24
    max_step_retries: int = 1
    command_timeout_s: float = 30.0

    approval_required_for_write: bool = True
    require_approval_for_delete: bool = True
    require_approval_for_command: bool = True
    auto_resume: bool = True
    allow_restricted_commands: bool = True
    deny_system_changes: bool = True

    blocked_dir_names: List[str] = field(
        default_factory=lambda: [
            ".git",
            ".hg",
            ".svn",
            "node_modules",
            "__pycache__",
            ".pytest_cache",
            ".mypy_cache",
            ".ruff_cache",
            ".venv",
            "venv",
            "env",
            "dist",
            "build",
        ]
    )
    blocked_file_patterns: List[str] = field(
        default_factory=lambda: [
            ".env",
            ".env.local",
            ".env.production",
            "*.pem",
            "*.key",
            "*.p12",
            "*.pfx",
            "*.jks",
            "*.kdbx",
            "id_rsa*",
            "credentials*",
            "secrets.*",
            "*.secret",
        ]
    )
    allowed_commands: List[str] = field(default_factory=lambda: ["unittest", "py_compile"])
    language: str = "en"

    # ---------------------------------------------------------------- paths

    def resolved_base(self) -> Path:
        return Path(self.base_dir).resolve()

    def resolved_db_path(self) -> Path:
        path = Path(self.db_path)
        return path if path.is_absolute() else self.resolved_base() / path

    def resolved_backup_dir(self) -> Path:
        path = Path(self.backup_dir)
        return path if path.is_absolute() else self.resolved_base() / path

    def resolved_trash_dir(self) -> Path:
        path = Path(self.trash_dir)
        return path if path.is_absolute() else self.resolved_base() / path

    def resolved_inbox_dir(self) -> Path:
        path = Path(self.inbox_dir)
        return path if path.is_absolute() else self.resolved_base() / path

    # ------------------------------------------------------------ validation

    def validate(self) -> None:
        if self.max_file_bytes < 1024:
            raise ValueError("max_file_bytes must be at least 1 KB.")
        if self.max_total_read_chars < 1000:
            raise ValueError("max_total_read_chars must be at least 1000.")
        if self.max_files_per_task < 1:
            raise ValueError("max_files_per_task must be >= 1.")
        if self.max_web_results < 1 or self.max_web_results > 25:
            raise ValueError("max_web_results must be between 1 and 25.")
        if self.max_steps < 3:
            raise ValueError("max_steps must be at least 3.")
        if self.max_step_retries < 0 or self.max_step_retries > 5:
            raise ValueError("max_step_retries must be between 0 and 5.")
        if self.command_timeout_s < 1 or self.command_timeout_s > 120:
            raise ValueError("command_timeout_s must be between 1 and 120 seconds.")
        if self.language not in ("en", "hu"):
            raise ValueError("language must be 'en' or 'hu'.")
        if not self.allowed_commands:
            raise ValueError("At least one restricted command must be allowlisted.")

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data.update(
            {
                "resolved_base_dir": str(self.resolved_base()),
                "resolved_db_path": str(self.resolved_db_path()),
                "resolved_backup_dir": str(self.resolved_backup_dir()),
                "resolved_trash_dir": str(self.resolved_trash_dir()),
                "resolved_inbox_dir": str(self.resolved_inbox_dir()),
                "safety": {
                    "approval_required_for_write": self.approval_required_for_write,
                    "require_approval_for_delete": self.require_approval_for_delete,
                    "require_approval_for_command": self.require_approval_for_command,
                    "deny_system_changes": self.deny_system_changes,
                    "allow_restricted_commands": self.allow_restricted_commands,
                    "allowed_commands": list(self.allowed_commands),
                    "auto_resume": self.auto_resume,
                    "backup_before_modification": True,
                    "delete_to_trash": True,
                    "downloaded_code_execution": "disabled",
                },
            }
        )
        return data


def load_ghost_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
) -> GhostConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = GhostConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_base() / "config" / "ghost_agent.json"
    if target.exists():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = {}
        if isinstance(raw, dict):
            for key, value in raw.items():
                if key not in GhostConfig.__dataclass_fields__:
                    continue
                if key in ("blocked_dir_names", "blocked_file_patterns", "allowed_commands"):
                    setattr(cfg, key, _as_list(value, getattr(cfg, key)))
                elif key in ("base_dir", "db_path", "backup_dir", "trash_dir", "inbox_dir"):
                    setattr(cfg, key, str(value))
                elif key in ("max_file_bytes", "max_total_read_chars", "max_files_per_task",
                             "max_web_results", "max_steps", "max_step_retries"):
                    setattr(cfg, key, int(value))
                elif key == "command_timeout_s":
                    setattr(cfg, key, float(value))
                elif key in (
                    "approval_required_for_write",
                    "require_approval_for_delete",
                    "require_approval_for_command",
                    "auto_resume",
                    "allow_restricted_commands",
                    "deny_system_changes",
                ):
                    setattr(cfg, key, bool(value))
                elif key == "language":
                    setattr(cfg, key, str(value))
    cfg.validate()
    return cfg


@dataclass
class TaskClassification:
    """Result of interpreting a user request."""

    intent: str = "general_task"
    complexity: str = "moderate"
    language: str = "en"
    confidence: float = 0.5
    summary: str = ""
    capabilities: List[str] = field(default_factory=list)
    risk_level: str = "low"
    requires_changes: bool = False
    requires_web: bool = False
    requires_documents: bool = False
    requires_tests: bool = False
    sources: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PlanStep:
    """A single dependency-ordered action in a Ghost workflow."""

    step_id: str
    action: str
    title: str
    description: str = ""
    dependencies: List[str] = field(default_factory=list)
    params: Dict[str, Any] = field(default_factory=dict)
    requires_approval: bool = False
    risk_level: str = "low"
    optional: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PlanStep":
        known = {field.name for field in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        clean = {k: v for k, v in data.items() if k in known}
        clean.setdefault("dependencies", [])
        clean.setdefault("params", {})
        return cls(**clean)


@dataclass
class Workflow:
    """A persisted agent workflow with its plan and execution state."""

    workflow_id: str
    request: str
    classification: TaskClassification
    steps: List[PlanStep] = field(default_factory=list)
    status: str = "draft"
    actor: str = "user"
    options: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    error: Optional[str] = None
    final_report: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "request": self.request,
            "classification": self.classification.to_dict(),
            "steps": [step.to_dict() for step in self.steps],
            "status": self.status,
            "actor": self.actor,
            "options": self.options,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
            "final_report": self.final_report,
        }


@dataclass
class Approval:
    """Explicit human decision gate for a sensitive workflow step or change batch."""

    approval_id: str
    workflow_id: str
    step_id: str
    action: str
    target: str
    rationale: str
    risk_level: str = "medium"
    status: str = "pending"
    payload: Dict[str, Any] = field(default_factory=dict)
    requested_at: str = field(default_factory=utc_now_iso)
    decided_at: Optional[str] = None
    decided_by: Optional[str] = None
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class FileChange:
    """A prepared file operation with backup/trash and lifecycle metadata."""

    change_id: str
    workflow_id: str
    step_id: str
    path: str
    operation: str  # create | modify | delete
    status: str = "pending"
    backup_path: Optional[str] = None
    trash_path: Optional[str] = None
    original_sha256: Optional[str] = None
    proposed_sha256: Optional[str] = None
    unified_diff: str = ""
    rationale: str = ""
    original_content: str = ""
    proposed_content: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    applied_at: Optional[str] = None
    rolled_back_at: Optional[str] = None
    rollback_available: bool = True
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        # Never dump full file contents in list views; callers can request details.
        data.pop("original_content", None)
        data.pop("proposed_content", None)
        return data


@dataclass
class ExecutionRecord:
    """Audit record for one step attempt (including restricted commands)."""

    execution_id: str
    workflow_id: str
    step_id: str
    action: str
    ok: bool
    command: Optional[List[str]] = None
    exit_code: Optional[int] = None
    output_excerpt: str = ""
    error: str = ""
    started_at: str = field(default_factory=utc_now_iso)
    finished_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def sanitize_filename(name: str, fallback: str = "document") -> str:
    """Return a single-safe-path filename for uploads and temporary documents."""

    raw = str(name or "").replace("\\", "/").split("/")[-1].strip()
    raw = "".join(ch for ch in raw if ch not in '\x00\r\n')
    raw = raw.strip(" .")
    if not raw or raw in (".", ".."):
        raw = fallback
    return raw[:180]