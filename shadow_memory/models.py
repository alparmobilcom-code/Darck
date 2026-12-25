"""
DARCK NEURAL CORE — Shadow Memory Data Models & Configuration (Phase 06)
Defines user-approved, privacy-screened memory records with scope, categorization,
importance, expiration, relationships, and retrieval contracts.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

MAX_TITLE_CHARS = 240
MAX_CONTENT_CHARS = 40_000
DEFAULT_TTL_DAYS = 90


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().isoformat()


def parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class MemoryScope(str, Enum):
    USER = "user"
    PROJECT = "project"
    CONVERSATION = "conversation"


class MemoryCategory(str, Enum):
    PREFERENCE = "preference"
    PROJECT = "project"
    CONVERSATION_SUMMARY = "conversation_summary"
    CONTEXT = "context"
    FACT = "fact"
    TASK = "task"
    NOTE = "note"


class RetentionPolicy(str, Enum):
    TTL = "ttl"
    SESSION = "session"
    PERMANENT = "permanent"


class MemoryRelationType(str, Enum):
    RELATES_TO = "relates_to"
    SUPPORTS = "supports"
    SUPERSEDES = "supersedes"
    PART_OF = "part_of"
    DERIVED_FROM = "derived_from"


VALID_SCOPES = tuple(s.value for s in MemoryScope)
VALID_CATEGORIES = tuple(c.value for c in MemoryCategory)
VALID_RETENTION_POLICIES = tuple(r.value for r in RetentionPolicy)
VALID_RELATION_TYPES = tuple(r.value for r in MemoryRelationType)

_WS_RE = re.compile(r"\s+")
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def normalize_text(value: str) -> str:
    return _WS_RE.sub(" ", (value or "").strip().lower())


def normalize_category(value: Optional[str]) -> str:
    cat = normalize_text(value or "note")
    cat = re.sub(r"[^a-z0-9 _-]", "", cat).strip().replace(" ", "_")
    return cat[:48] or "note"


def normalize_tags(tags: Optional[Iterable[str] | str]) -> List[str]:
    if tags is None:
        return []
    raw = re.split(r"[,\n]", tags) if isinstance(tags, str) else [str(t) for t in tags]
    out: List[str] = []
    seen: set[str] = set()
    for item in raw:
        tag = re.sub(r"[^a-z0-9 _-]", "", normalize_text(item)).strip().replace(" ", "_")[:40]
        if tag and tag not in seen:
            seen.add(tag)
            out.append(tag)
    return out[:25]


def tokenize(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(normalize_text(text)))


def compute_content_hash(title: str, content: str) -> str:
    return hashlib.sha256(f"{normalize_text(title)}\n{normalize_text(content)}".encode("utf-8")).hexdigest()


def importance_label(importance: float) -> str:
    if importance >= 0.85:
        return "critical"
    if importance >= 0.65:
        return "high"
    if importance >= 0.40:
        return "medium"
    return "low"


def compute_effective_importance(
    base_importance: float,
    pinned: bool = False,
    access_count: int = 0,
    expired: bool = False,
) -> float:
    """Bounded 4 GB-friendly importance score with pin + recall reinforcement."""
    score = float(base_importance)
    if pinned:
        score = max(score, 0.90)
    score += min(0.10, max(0, access_count) * 0.01)
    if expired:
        score *= 0.25
    return round(min(1.0, max(0.0, score)), 4)


def compute_expiration(
    retention_policy: str,
    ttl_days: Optional[int],
    default_ttl_days: int,
    created_at: Optional[str] = None,
) -> Optional[str]:
    if retention_policy == RetentionPolicy.PERMANENT.value:
        return None
    days = default_ttl_days if ttl_days is None else int(ttl_days)
    if days <= 0:
        return None
    base = parse_iso(created_at) or utc_now()
    return (base + timedelta(days=days)).isoformat()


def is_expired(expires_at: Optional[str], now: Optional[datetime] = None) -> bool:
    exp = parse_iso(expires_at)
    if exp is None:
        return False
    return exp <= (now or utc_now())


@dataclass
class Approval:
    """Explicit user consent record required for every stored memory."""

    approved_by: str
    approved_at: str = field(default_factory=utc_now_iso)
    approved: bool = True
    note: str = ""

    def validate(self) -> None:
        if not self.approved:
            raise ValueError("Memory storage requires explicit user approval (approved=True).")
        if not str(self.approved_by or "").strip():
            raise ValueError("Memory storage requires a non-empty approved_by user identity.")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Optional[Dict[str, Any] | "Approval"]) -> "Approval":
        if isinstance(raw, cls):
            return raw
        data = raw or {}
        return cls(
            approved_by=str(data.get("approved_by") or "").strip(),
            approved_at=str(data.get("approved_at") or utc_now_iso()),
            approved=bool(data.get("approved", True)),
            note=str(data.get("note") or "").strip(),
        )


@dataclass
class PrivacyScreening:
    """Audit metadata describing privacy checks applied to a memory."""

    secrets_detected: bool = False
    sensitive_pii_detected: bool = False
    pii_explicitly_allowed: bool = False
    screening_note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Optional[Dict[str, Any] | "PrivacyScreening"]) -> "PrivacyScreening":
        if isinstance(raw, cls):
            return raw
        data = raw or {}
        return cls(
            secrets_detected=bool(data.get("secrets_detected", False)),
            sensitive_pii_detected=bool(data.get("sensitive_pii_detected", False)),
            pii_explicitly_allowed=bool(data.get("pii_explicitly_allowed", False)),
            screening_note=str(data.get("screening_note") or ""),
        )


@dataclass
class MemoryItem:
    """A user-approved, privacy-screened, inspectable memory record."""

    title: str
    content: str
    approval: Approval
    scope: str = MemoryScope.USER.value
    project: Optional[str] = None
    session_id: Optional[str] = None
    category: str = MemoryCategory.NOTE.value
    tags: List[str] = field(default_factory=list)
    importance: float = 0.50
    pinned: bool = False
    retention_policy: str = RetentionPolicy.TTL.value
    ttl_days: Optional[int] = None
    expires_at: Optional[str] = None
    source: str = "user"
    conversation_turn_count: Optional[int] = None
    privacy: PrivacyScreening = field(default_factory=PrivacyScreening)
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    last_accessed_at: Optional[str] = None
    access_count: int = 0
    revision: int = 1
    quarantined: bool = False
    content_hash: str = ""
    memory_id: Optional[int] = None
    relationships: List[Dict[str, Any]] = field(default_factory=list)
    history: List[Dict[str, Any]] = field(default_factory=list)

    def validate(self) -> None:
        self.title = str(self.title or "").strip()
        self.content = str(self.content or "").strip()
        if not self.title:
            raise ValueError("Memory title is required.")
        if len(self.title) > MAX_TITLE_CHARS:
            raise ValueError(f"Memory title exceeds {MAX_TITLE_CHARS} characters.")
        if not self.content:
            raise ValueError("Memory content is required.")
        if len(self.content) > MAX_CONTENT_CHARS:
            raise ValueError(f"Memory content exceeds {MAX_CONTENT_CHARS} characters.")
        self.approval = Approval.from_dict(self.approval)
        self.approval.validate()
        if self.scope not in VALID_SCOPES:
            raise ValueError(f"Invalid memory scope '{self.scope}'.")
        self.category = normalize_category(self.category)
        self.tags = normalize_tags(self.tags)
        if self.retention_policy not in VALID_RETENTION_POLICIES:
            raise ValueError(f"Invalid retention_policy '{self.retention_policy}'.")
        self.importance = float(self.importance)
        if not (0.0 <= self.importance <= 1.0):
            raise ValueError("Importance must be between 0.0 and 1.0.")
        if self.scope == MemoryScope.PROJECT.value and not str(self.project or "").strip():
            raise ValueError("Project memory requires a non-empty project name.")
        self.project = (str(self.project).strip() or None) if self.project else None
        self.session_id = (str(self.session_id).strip() or None) if self.session_id else None
        if self.ttl_days is not None:
            self.ttl_days = int(self.ttl_days)
            if self.ttl_days < 0 or self.ttl_days > 3650:
                raise ValueError("ttl_days must be between 0 and 3650.")
        self.privacy = PrivacyScreening.from_dict(self.privacy)
        self.content_hash = compute_content_hash(self.title, self.content)

    @property
    def expired(self) -> bool:
        return is_expired(self.expires_at)

    @property
    def effective_importance(self) -> float:
        return compute_effective_importance(self.importance, self.pinned, self.access_count, self.expired)

    def to_dict(self, include_relations: bool = True, include_history: bool = False) -> Dict[str, Any]:
        data = asdict(self)
        data.pop("expired", None)
        data.pop("effective_importance", None)
        data["id"] = self.memory_id
        data["is_expired"] = self.expired
        data["effective_importance"] = self.effective_importance
        data["importance_label"] = importance_label(self.effective_importance)
        if not include_relations:
            data.pop("relationships", None)
        if not include_history:
            data.pop("history", None)
        return data

    def to_snapshot(self) -> Dict[str, Any]:
        return self.to_dict(include_relations=False, include_history=False)


@dataclass
class MemoryRelationship:
    source_id: int
    target_id: int
    relation_type: str
    note: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    relationship_id: Optional[int] = None

    def validate(self) -> None:
        if self.source_id == self.target_id:
            raise ValueError("A memory cannot be linked to itself.")
        if self.relation_type not in VALID_RELATION_TYPES:
            raise ValueError(f"Invalid relation_type '{self.relation_type}'.")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class MemoryHistoryEntry:
    memory_id: Optional[int]
    action: str
    revision: int
    snapshot: Dict[str, Any]
    actor: str = "user"
    message: str = ""
    changed_at: str = field(default_factory=utc_now_iso)
    history_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class MemoryConfig:
    """Lightweight configuration tuned for 4 GB RAM machines."""

    db_path: str = "data/shadow_memory.db"
    backup_dir: str = "data/backups"
    config_file: str = "config/shadow_memory.json"
    base_dir: str = field(default_factory=lambda: str(Path(__file__).resolve().parent.parent))
    auto_backup_before_migration: bool = True
    default_ttl_days: int = DEFAULT_TTL_DAYS
    max_retrieval_items: int = 12
    related_expansion_limit: int = 3
    require_explicit_approval: bool = True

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
        if not str(self.db_path or "").strip():
            raise ValueError("db_path cannot be empty.")
        if self.default_ttl_days < 0 or self.default_ttl_days > 3650:
            raise ValueError("default_ttl_days must be between 0 and 3650.")
        if self.max_retrieval_items < 1 or self.max_retrieval_items > 50:
            raise ValueError("max_retrieval_items must be between 1 and 50.")
        if self.related_expansion_limit < 0 or self.related_expansion_limit > 10:
            raise ValueError("related_expansion_limit must be between 0 and 10.")

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["resolved_db_path"] = str(self.resolved_db_path())
        data["resolved_backup_dir"] = str(self.resolved_backup_dir())
        return data


def load_memory_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
) -> MemoryConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = MemoryConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.exists():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Memory config file {target} must contain a JSON object.")
        allowed = set(MemoryConfig.__dataclass_fields__.keys())
        for key, value in payload.items():
            if key in allowed and key != "base_dir":
                setattr(cfg, key, value)
        cfg.config_file = str(target)
    env_db = os.environ.get("DNC_MEMORY_DB_PATH", "").strip()
    if env_db:
        cfg.db_path = env_db
    cfg.validate()
    return cfg
