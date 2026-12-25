"""
DARCK NEURAL CORE — Dark Shield Security Subsystem Models & Config (Phase 09)
Data models for runtime security policies, audit logging, role permissions, and config.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# Predefined Roles & Permissions
ROLE_PERMISSIONS: Dict[str, Set[str]] = {
    "admin": {"read", "write", "exec", "admin", "backup", "policy_control"},
    "operator": {"read", "write", "backup"},
    "viewer": {"read"},
}

DEFAULT_BLOCKED_EXTENSIONS = [
    ".exe", ".bat", ".cmd", ".sh", ".ps1", ".vbs", ".dll", ".so", ".dylib", ".com", ".scr", ".pif", ".jar", ".msi"
]

DEFAULT_ALLOWED_EXTENSIONS = [
    ".txt", ".md", ".json", ".csv", ".pdf", ".py", ".html", ".css", ".js", ".png", ".jpg", ".jpeg", ".webp", ".zip", ".tar", ".gz"
]


@dataclass
class DarkShieldConfig:
    """Runtime configuration for Phase 09 Dark Shield protection subsystem."""

    api_auth_enabled: bool = False
    default_role: str = "operator"
    rate_limit_enabled: bool = True
    max_requests_per_minute: int = 120
    path_traversal_protection: bool = True
    upload_validation_enabled: bool = True
    secret_masking_enabled: bool = True
    localhost_only_binding: bool = True
    max_upload_size_bytes: int = 10 * 1024 * 1024
    allowed_upload_extensions: List[str] = field(default_factory=lambda: list(DEFAULT_ALLOWED_EXTENSIONS))
    blocked_upload_extensions: List[str] = field(default_factory=lambda: list(DEFAULT_BLOCKED_EXTENSIONS))
    db_path: str = "data/dark_shield.db"
    backup_dir: str = "data/backups/dark_shield"
    config_file: str = "config/dark_shield.json"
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
        if self.max_requests_per_minute < 5 or self.max_requests_per_minute > 10000:
            raise ValueError("max_requests_per_minute must be between 5 and 10000.")
        if self.max_upload_size_bytes < 1024 or self.max_upload_size_bytes > 100 * 1024 * 1024:
            raise ValueError("max_upload_size_bytes must be between 1 KB and 100 MB.")
        if self.default_role not in ROLE_PERMISSIONS:
            raise ValueError(f"Invalid default_role '{self.default_role}'. Allowed: {sorted(ROLE_PERMISSIONS.keys())}.")
        self.allowed_upload_extensions = [
            e.strip().lower() if e.strip().startswith(".") else "." + e.strip().lower()
            for e in self.allowed_upload_extensions if str(e).strip()
        ]
        self.blocked_upload_extensions = [
            e.strip().lower() if e.strip().startswith(".") else "." + e.strip().lower()
            for e in self.blocked_upload_extensions if str(e).strip()
        ]

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["resolved_db_path"] = str(self.resolved_db_path())
        data["resolved_backup_dir"] = str(self.resolved_backup_dir())
        return data


def load_shield_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
) -> DarkShieldConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = DarkShieldConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.exists():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Dark Shield config {target} must be a JSON object.")
        allowed = set(DarkShieldConfig.__dataclass_fields__.keys())
        for key, value in payload.items():
            if key in allowed and key != "base_dir":
                setattr(cfg, key, value)
        cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_shield_config(cfg: DarkShieldConfig, config_path: Optional[Path | str] = None) -> Path:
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
class SecurityAuditEvent:
    """Immutable security audit log entry."""

    event_type: str
    severity: str  # "high" | "medium" | "low" | "info"
    summary: str
    details: Dict[str, Any] = field(default_factory=dict)
    actor: str = "system"
    client_ip: str = "127.0.0.1"
    created_at: str = field(default_factory=utc_now_iso)
    event_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class GuardrailPolicy:
    """Configurable security policy/rule within Dark Shield."""

    policy_id: str
    title: str
    description: str
    enabled: bool
    severity: str  # "high" | "medium" | "low"
    category: str  # "authentication" | "access_control" | "input_protection" | "system_defense"
    weight: int = 20

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
