"""
DARCK NEURAL CORE — Code Intelligence Data Models & Config (Phase 08)
Safe static analysis for Python, HTML, CSS, JavaScript, and JSON.
Never executes untrusted code automatically.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


SUPPORTED_LANGUAGES = ("python", "html", "css", "javascript", "json")

EXTENSION_TO_LANGUAGE: Dict[str, str] = {
    ".py": "python",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".json": "json",
}


@dataclass
class CodeIntelligenceConfig:
    """Runtime configuration for Phase 08 Code Intelligence."""

    db_path: str = "data/code_intelligence.db"
    backup_dir: str = "data/backups/code_intel"
    config_file: str = "config/code_intelligence.json"
    max_file_bytes: int = 512 * 1024
    max_scan_files: int = 400
    execution_timeout_s: float = 10.0
    require_explicit_approval: bool = True
    supported_extensions: List[str] = field(
        default_factory=lambda: sorted(EXTENSION_TO_LANGUAGE.keys())
    )
    ignored_dirs: List[str] = field(
        default_factory=lambda: [
            ".git", "__pycache__", ".venv", "venv", "node_modules",
            ".pytest_cache", "backups", ".mypy_cache",
        ]
    )
    base_dir: str = field(default_factory=lambda: str(Path(__file__).resolve().parent.parent))

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_backup_dir(self) -> Path:
        p = Path(self.backup_dir)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.max_file_bytes < 1024 or self.max_file_bytes > 5 * 1024 * 1024:
            raise ValueError("max_file_bytes must be between 1 KB and 5 MB.")
        if self.max_scan_files < 1 or self.max_scan_files > 5000:
            raise ValueError("max_scan_files must be between 1 and 5000.")
        if self.execution_timeout_s < 1.0 or self.execution_timeout_s > 60.0:
            raise ValueError("execution_timeout_s must be between 1.0 and 60.0 seconds.")
        self.supported_extensions = [
            e.strip().lower() if e.strip().startswith(".") else "." + e.strip().lower()
            for e in self.supported_extensions
            if str(e).strip()
        ]
        self.ignored_dirs = [str(d).strip() for d in self.ignored_dirs if str(d).strip()]

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["resolved_db_path"] = str(self.resolved_db_path())
        data["resolved_backup_dir"] = str(self.resolved_backup_dir())
        return data


def load_code_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
) -> CodeIntelligenceConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = CodeIntelligenceConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.exists():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Code Intelligence config {target} must be a JSON object.")
        allowed = set(CodeIntelligenceConfig.__dataclass_fields__.keys())
        for key, value in payload.items():
            if key in allowed and key != "base_dir":
                setattr(cfg, key, value)
        cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_code_config(cfg: CodeIntelligenceConfig, config_path: Optional[Path | str] = None) -> Path:
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


@dataclass
class CodeIssue:
    """Single syntax, static analysis, or security finding with explanation and suggestion."""

    code: str
    severity: str  # "error" | "warning" | "info"
    line: int
    column: int
    message: str
    explanation: str
    suggestion: str
    category: str = "static"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class FileAnalysis:
    """Complete read-only static analysis result for one source file or snippet."""

    file_path: str
    language: str
    syntax_ok: bool
    line_count: int
    size_bytes: int
    sha256: str
    complexity_score: int
    complexity_label: str
    symbols: List[Dict[str, Any]] = field(default_factory=list)
    dependencies: List[Dict[str, Any]] = field(default_factory=list)
    issues: List[CodeIssue] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)
    test_recommendations: List[str] = field(default_factory=list)
    documentation_md: str = ""
    analyzed_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["issues"] = [i.to_dict() if isinstance(i, CodeIssue) else i for i in self.issues]
        data["issue_counts"] = {
            "error": sum(1 for i in self.issues if i.severity == "error"),
            "warning": sum(1 for i in self.issues if i.severity == "warning"),
            "info": sum(1 for i in self.issues if i.severity == "info"),
        }
        return data


@dataclass
class ChangeProposal:
    """Backup-protected proposed file modification requiring explicit user approval."""

    file_path: str
    original_sha256: str
    proposed_sha256: str
    unified_diff: str
    rationale: str
    status: str = "pending"  # pending | approved | applied | rejected | rolled_back
    backup_path: str = ""
    approved_by: str = ""
    approved_at: Optional[str] = None
    test_command: str = ""
    test_passed: Optional[bool] = None
    test_output: str = ""
    rollback_recommended: bool = False
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    proposal_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ChangeReport:
    """Immutable audit entry for project change lifecycle events."""

    proposal_id: Optional[int]
    event_type: str
    summary: str
    details: Dict[str, Any] = field(default_factory=dict)
    actor: str = "operator"
    created_at: str = field(default_factory=utc_now_iso)
    report_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
