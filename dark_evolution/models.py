"""
DARCK NEURAL CORE — Dark Evolution Data Models & Config (Phase 10)
Controlled self-improvement proposal system: findings, proposals, isolated test runs,
deployment/rollback records, change reports and complete development history.

Safety invariants encoded here:
- Production code is NEVER modified without explicit user approval, passing isolated tests
  and an explicit user-controlled deployment call.
- Security rules, permissions, configuration and credentials are protected paths that
  Dark Evolution refuses to modify, regardless of configuration.
"""

from __future__ import annotations

import fnmatch
import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class ProtectedPathError(ValueError):
    """Raised when a proposal targets a protected security/permission/credential path."""


# Mandatory, non-removable protection patterns. Even if the JSON config removes its own
# extra patterns, these always apply so Dark Evolution can never patch security rules,
# permissions, governance code, configuration or credentials.
MANDATORY_PROTECTED_PATTERNS: List[str] = [
    "dark_shield/*",
    "dark_shield/**",
    "dark_evolution/*",
    "dark_evolution/**",
    "config/*",
    "config/**",
    "core/config.py",
    ".env",
    ".env.*",
    "*.env",
    "**/.env",
    "**/.env.*",
    "*.pem",
    "*.key",
    "*.crt",
    "*.p12",
    "*.pfx",
    "**/*.pem",
    "**/*.key",
    "**/*.crt",
    "**/*.p12",
    "**/*.pfx",
    "*credential*",
    "*credentials*",
    "**/*credential*",
    "**/*credentials*",
    "*secret*",
    "*secrets*",
    "**/*secret*",
    "**/*secrets*",
    ".git/*",
    ".git/**",
]


def is_protected_path(rel_path: str, extra_patterns: Optional[List[str]] = None) -> Tuple[bool, str]:
    """
    Return (is_protected, matched_pattern) for a project-relative POSIX path.

    Matching is case-insensitive and checks both the full relative path and the
    file/directory basename so patterns like '.env' also protect 'subdir/.env'.
    """
    raw = str(rel_path or "").replace("\\", "/").strip().lstrip("./")
    if not raw:
        return False, ""
    lowered = raw.lower()
    basename = lowered.rsplit("/", 1)[-1]
    patterns = list(MANDATORY_PROTECTED_PATTERNS) + [str(p) for p in (extra_patterns or []) if str(p).strip()]
    for pat in patterns:
        p = pat.replace("\\", "/").lower().lstrip("./")
        if not p:
            continue
        if fnmatch.fnmatch(lowered, p) or fnmatch.fnmatch(basename, p):
            return True, pat
    return False, ""


@dataclass
class DarkEvolutionConfig:
    """Runtime configuration for Phase 10 Dark Evolution."""

    db_path: str = "data/dark_evolution.db"
    workspace_dir: str = "data/evolution_workspace"
    backup_dir: str = "data/backups/dark_evolution"
    config_file: str = "config/dark_evolution.json"

    max_file_bytes: int = 512 * 1024
    max_scan_files: int = 400
    max_patch_bytes: int = 256 * 1024
    test_timeout_s: float = 30.0
    max_findings_per_scan: int = 600

    # Thresholds for architectural / performance heuristics
    large_module_lines: int = 700
    long_function_lines: int = 80
    high_complexity_threshold: int = 20

    # Mandatory governance switches (kept explicit & public)
    require_explicit_approval: bool = True
    require_passing_tests: bool = True

    # Extra protected patterns on top of MANDATORY_PROTECTED_PATTERNS
    protected_paths: List[str] = field(default_factory=list)

    supported_extensions: List[str] = field(
        default_factory=lambda: [".py", ".html", ".htm", ".css", ".js", ".mjs", ".cjs", ".json"]
    )
    ignored_dirs: List[str] = field(
        default_factory=lambda: [
            ".git", "__pycache__", ".venv", "venv", "node_modules",
            ".pytest_cache", ".mypy_cache", "data", "logs", "backups",
        ]
    )
    base_dir: str = field(default_factory=lambda: str(Path(__file__).resolve().parent.parent))

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_workspace_dir(self) -> Path:
        p = Path(self.workspace_dir)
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
        if self.max_patch_bytes < 1024 or self.max_patch_bytes > 2 * 1024 * 1024:
            raise ValueError("max_patch_bytes must be between 1 KB and 2 MB.")
        if self.test_timeout_s < 1.0 or self.test_timeout_s > 120.0:
            raise ValueError("test_timeout_s must be between 1.0 and 120.0 seconds.")
        if self.max_findings_per_scan < 10 or self.max_findings_per_scan > 5000:
            raise ValueError("max_findings_per_scan must be between 10 and 5000.")
        if self.large_module_lines < 100:
            raise ValueError("large_module_lines must be at least 100.")
        if self.long_function_lines < 20:
            raise ValueError("long_function_lines must be at least 20.")
        if self.high_complexity_threshold < 5:
            raise ValueError("high_complexity_threshold must be at least 5.")
        if not self.require_explicit_approval:
            raise ValueError("require_explicit_approval cannot be disabled: explicit user approval is mandatory.")
        if not self.require_passing_tests:
            raise ValueError("require_passing_tests cannot be disabled: passing isolated tests are mandatory.")
        self.supported_extensions = [
            e.strip().lower() if e.strip().startswith(".") else "." + e.strip().lower()
            for e in self.supported_extensions
            if str(e).strip()
        ]
        self.ignored_dirs = [str(d).strip() for d in self.ignored_dirs if str(d).strip()]
        self.protected_paths = [str(p).strip() for p in self.protected_paths if str(p).strip()]

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["resolved_db_path"] = str(self.resolved_db_path())
        data["resolved_workspace_dir"] = str(self.resolved_workspace_dir())
        data["resolved_backup_dir"] = str(self.resolved_backup_dir())
        data["mandatory_protected_patterns"] = list(MANDATORY_PROTECTED_PATTERNS)
        return data


def load_evolution_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
) -> DarkEvolutionConfig:
    """Load Dark Evolution config from JSON (if present) and validate it."""
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = DarkEvolutionConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.exists():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Dark Evolution config {target} must be a JSON object.")
        allowed = set(DarkEvolutionConfig.__dataclass_fields__.keys())
        for key, value in payload.items():
            if key in allowed and key != "base_dir":
                setattr(cfg, key, value)
        cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_evolution_config(cfg: DarkEvolutionConfig, config_path: Optional[Path | str] = None) -> Path:
    """Validate and atomically write Dark Evolution configuration JSON."""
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
class EvolutionProposal:
    """Backup-first, approval-gated, isolated-tested, user-deployed change proposal."""

    file_path: str
    original_sha256: str
    proposed_sha256: str
    unified_diff: str
    explanation: str
    status: str = "pending"  # pending | approved | rejected | tests_passed | tests_failed | deployed | rolled_back
    proposal_id: Optional[int] = None
    category: str = "architecture"  # bug | performance | architecture | manual
    finding_fingerprint: str = ""
    finding_code: str = ""
    patch_kind: str = "manual"
    rationale: str = ""
    backup_path: str = ""
    backup_sha256: str = ""
    approved_by: str = ""
    approved_at: Optional[str] = None
    test_code: str = ""
    test_file_path: str = ""
    test_passed: Optional[bool] = None
    baseline_passed: Optional[bool] = None
    last_test_run_id: Optional[int] = None
    comparison: Dict[str, Any] = field(default_factory=dict)
    deployed_by: str = ""
    deployed_at: Optional[str] = None
    rolled_back_by: str = ""
    rolled_back_at: Optional[str] = None
    created_by: str = "dark_evolution"
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self, include_content: bool = False) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "proposal_id": self.proposal_id,
            "file_path": self.file_path,
            "category": self.category,
            "finding_fingerprint": self.finding_fingerprint,
            "finding_code": self.finding_code,
            "patch_kind": self.patch_kind,
            "original_sha256": self.original_sha256,
            "proposed_sha256": self.proposed_sha256,
            "unified_diff": self.unified_diff,
            "rationale": self.rationale,
            "explanation": self.explanation,
            "status": self.status,
            "backup_path": self.backup_path,
            "backup_sha256": self.backup_sha256,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "test_code": self.test_code,
            "test_file_path": self.test_file_path,
            "test_passed": self.test_passed,
            "baseline_passed": self.baseline_passed,
            "last_test_run_id": self.last_test_run_id,
            "comparison": self.comparison,
            "deployed_by": self.deployed_by,
            "deployed_at": self.deployed_at,
            "rolled_back_by": self.rolled_back_by,
            "rolled_back_at": self.rolled_back_at,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
        if include_content:
            data["original_content"] = getattr(self, "_original_content", "")
            data["proposed_content"] = getattr(self, "_proposed_content", "")
        return data
