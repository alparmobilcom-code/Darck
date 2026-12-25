"""
DARCK NEURAL CORE — Knowledge Vault Data Models & Configuration (Phase 05)
Defines provenance-bearing knowledge records, verification/confidence contracts,
source references, relationships, history entries, and vault configuration.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

CONFIRMED_CONFIDENCE_THRESHOLD = 0.70
DEFAULT_CONFIDENCE = 0.50
MAX_TITLE_CHARS = 300
MAX_CONTENT_CHARS = 100_000
MAX_SUMMARY_CHARS = 2000


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class VerificationStatus(str, Enum):
    """Honest epistemic status of a knowledge record."""

    UNVERIFIED = "unverified"
    REVIEWED = "reviewed"
    VERIFIED = "verified"
    CONTRADICTED = "contradicted"
    RETRACTED = "retracted"


class OriginType(str, Enum):
    """How a knowledge record entered the vault."""

    MANUAL = "manual"
    DOCUMENT = "document"
    WEB = "web"
    DEEP_READER = "deep_reader"
    INFERENCE = "inference"
    IMPORT = "import"


class RelationType(str, Enum):
    """Typed semantic links between knowledge records."""

    RELATES_TO = "relates_to"
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    DERIVED_FROM = "derived_from"
    SUPERSEDES = "supersedes"
    PART_OF = "part_of"


VALID_VERIFICATION_STATUSES = tuple(s.value for s in VerificationStatus)
VALID_ORIGIN_TYPES = tuple(s.value for s in OriginType)
VALID_RELATION_TYPES = tuple(s.value for s in RelationType)
DEFAULT_CATEGORIES = ("general", "docs", "code", "web", "notes", "reference", "procedure", "observation")

_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_WS_RE = re.compile(r"\s+")


def normalize_text(value: str) -> str:
    return _WS_RE.sub(" ", (value or "").strip().lower())


def compute_content_hash(title: str, content: str) -> str:
    """Stable normalized SHA-256 used for exact duplicate detection."""
    canonical = f"{normalize_text(title)}\n{normalize_text(content)}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def tokenize(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(normalize_text(text)))


def jaccard_similarity(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def confidence_label(confidence: float) -> str:
    if confidence >= 0.85:
        return "high"
    if confidence >= CONFIRMED_CONFIDENCE_THRESHOLD:
        return "moderate"
    if confidence >= 0.35:
        return "low"
    return "very_low"


def is_confirmed_fact(verification_status: str, confidence: float) -> bool:
    """
    A record may only be presented as a confirmed fact when it is explicitly
    VERIFIED and its confidence meets the confirmed threshold.
    """
    return verification_status == VerificationStatus.VERIFIED.value and confidence >= CONFIRMED_CONFIDENCE_THRESHOLD


def verification_warning(verification_status: str, confidence: float) -> Optional[str]:
    if is_confirmed_fact(verification_status, confidence):
        return None
    if verification_status == VerificationStatus.RETRACTED.value:
        return "RETRACTED — do not treat this record as valid information."
    if verification_status == VerificationStatus.CONTRADICTED.value:
        return "CONTRADICTED — conflicting evidence exists; not a confirmed fact."
    if verification_status == VerificationStatus.VERIFIED.value:
        return f"Verified but low confidence ({confidence:.2f}); present with caution."
    return f"UNVERIFIED ({verification_status}, confidence {confidence:.2f}) — do not present as confirmed fact."


def normalize_category(category: Optional[str]) -> str:
    value = normalize_text(category or "general")
    value = re.sub(r"[^a-z0-9 _-]", "", value).strip().replace(" ", "_")
    return value[:48] or "general"


def normalize_tags(tags: Optional[Iterable[str] | str]) -> List[str]:
    if tags is None:
        return []
    if isinstance(tags, str):
        raw_items = [p for p in re.split(r"[,\n]", tags) if p]
    else:
        raw_items = [str(t) for t in tags]
    out: List[str] = []
    seen: set[str] = set()
    for raw in raw_items:
        tag = normalize_text(raw)
        tag = re.sub(r"[^a-z0-9 _-]", "", tag).strip().replace(" ", "_")
        tag = tag[:40]
        if tag and tag not in seen:
            seen.add(tag)
            out.append(tag)
    return out[:25]


@dataclass
class Provenance:
    """Mandatory origin/attribution metadata for every knowledge record."""

    origin_ref: str
    origin_type: str = OriginType.MANUAL.value
    author: str = ""
    method: str = ""
    source_url: Optional[str] = None
    collected_at: str = field(default_factory=utc_now_iso)

    def validate(self) -> None:
        if not str(self.origin_ref or "").strip():
            raise ValueError("Every knowledge item requires provenance with a non-empty origin_ref.")
        if self.origin_type not in VALID_ORIGIN_TYPES:
            raise ValueError(f"Invalid provenance origin_type '{self.origin_type}'.")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Optional[Dict[str, Any] | "Provenance"]) -> "Provenance":
        if isinstance(raw, cls):
            return raw
        if isinstance(raw, str):
            return cls(origin_ref=raw)
        data = raw or {}
        return cls(
            origin_ref=str(data.get("origin_ref") or data.get("source_ref") or "").strip(),
            origin_type=str(data.get("origin_type") or OriginType.MANUAL.value).strip().lower(),
            author=str(data.get("author") or "").strip(),
            method=str(data.get("method") or "").strip(),
            source_url=(str(data["source_url"]).strip() or None) if data.get("source_url") else None,
            collected_at=str(data.get("collected_at") or utc_now_iso()),
        )


@dataclass
class SourceReference:
    """Citable source backing a knowledge record."""

    title: str = ""
    url: Optional[str] = None
    citation: str = ""
    locator: str = ""
    retrieved_at: str = field(default_factory=utc_now_iso)
    source_id: Optional[int] = None
    knowledge_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "SourceReference":
        return cls(
            title=str(raw.get("title") or "").strip(),
            url=(str(raw["url"]).strip() or None) if raw.get("url") else None,
            citation=str(raw.get("citation") or "").strip(),
            locator=str(raw.get("locator") or "").strip(),
            retrieved_at=str(raw.get("retrieved_at") or utc_now_iso()),
            source_id=raw.get("source_id"),
            knowledge_id=raw.get("knowledge_id"),
        )


@dataclass
class KnowledgeItem:
    """A persistent, provenance-bearing, epistemic-status-tracked knowledge record."""

    title: str
    content: str
    provenance: Provenance
    category: str = "general"
    tags: List[str] = field(default_factory=list)
    summary: str = ""
    confidence: float = DEFAULT_CONFIDENCE
    verification_status: str = VerificationStatus.UNVERIFIED.value
    verified_at: Optional[str] = None
    verified_by: Optional[str] = None
    verification_note: Optional[str] = None
    created_by: str = "operator"
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    revision: int = 1
    content_hash: str = ""
    item_id: Optional[int] = None
    sources: List[SourceReference] = field(default_factory=list)
    relationships: List[Dict[str, Any]] = field(default_factory=list)
    history: List[Dict[str, Any]] = field(default_factory=list)

    def validate(self) -> None:
        self.title = str(self.title or "").strip()
        self.content = str(self.content or "").strip()
        if not self.title:
            raise ValueError("Knowledge title is required.")
        if len(self.title) > MAX_TITLE_CHARS:
            raise ValueError(f"Knowledge title exceeds {MAX_TITLE_CHARS} characters.")
        if not self.content:
            raise ValueError("Knowledge content is required.")
        if len(self.content) > MAX_CONTENT_CHARS:
            raise ValueError(f"Knowledge content exceeds {MAX_CONTENT_CHARS} characters.")
        self.summary = str(self.summary or "").strip()[:MAX_SUMMARY_CHARS]
        self.category = normalize_category(self.category)
        self.tags = normalize_tags(self.tags)
        self.confidence = float(self.confidence)
        if not (0.0 <= self.confidence <= 1.0):
            raise ValueError("Confidence must be between 0.0 and 1.0.")
        if self.verification_status not in VALID_VERIFICATION_STATUSES:
            raise ValueError(f"Invalid verification_status '{self.verification_status}'.")
        self.provenance = Provenance.from_dict(self.provenance)
        self.provenance.validate()
        self.content_hash = compute_content_hash(self.title, self.content)

    @property
    def is_confirmed(self) -> bool:
        return is_confirmed_fact(self.verification_status, self.confidence)

    def to_dict(self, include_relations: bool = True, include_history: bool = False) -> Dict[str, Any]:
        data = asdict(self)
        data.pop("is_confirmed", None)
        data["id"] = self.item_id
        data["is_confirmed_fact"] = self.is_confirmed
        data["confidence_label"] = confidence_label(self.confidence)
        data["verification_warning"] = verification_warning(self.verification_status, self.confidence)
        data["sources"] = [
            s.to_dict() if isinstance(s, SourceReference) else s for s in self.sources
        ]
        if not include_relations:
            data.pop("relationships", None)
        if not include_history:
            data.pop("history", None)
        return data

    def to_snapshot(self) -> Dict[str, Any]:
        """Serializable snapshot stored in knowledge history."""
        return self.to_dict(include_relations=False, include_history=False)


@dataclass
class KnowledgeRelationship:
    source_id: int
    target_id: int
    relation_type: str
    note: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    relationship_id: Optional[int] = None

    def validate(self) -> None:
        if self.source_id == self.target_id:
            raise ValueError("A knowledge item cannot relate to itself.")
        if self.relation_type not in VALID_RELATION_TYPES:
            raise ValueError(f"Invalid relation_type '{self.relation_type}'.")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class KnowledgeHistoryEntry:
    knowledge_id: Optional[int]
    action: str
    revision: int
    snapshot: Dict[str, Any]
    actor: str = "operator"
    message: str = ""
    changed_at: str = field(default_factory=utc_now_iso)
    history_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class VaultConfig:
    """Lightweight configuration for the persistent Knowledge Vault."""

    db_path: str = "data/knowledge_vault.db"
    backup_dir: str = "data/backups"
    config_file: str = "config/knowledge_vault.json"
    base_dir: str = field(default_factory=lambda: str(Path(__file__).resolve().parent.parent))
    auto_backup_before_migration: bool = True
    duplicate_similarity_threshold: float = 0.85
    backup_retention_count: int = 10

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
        if not (0.5 <= self.duplicate_similarity_threshold <= 1.0):
            raise ValueError("duplicate_similarity_threshold must be between 0.5 and 1.0.")
        if self.backup_retention_count < 1 or self.backup_retention_count > 100:
            raise ValueError("backup_retention_count must be between 1 and 100.")

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["resolved_db_path"] = str(self.resolved_db_path())
        data["resolved_backup_dir"] = str(self.resolved_backup_dir())
        return data


def load_vault_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
) -> VaultConfig:
    """Load vault config with defaults -> JSON file -> DNC_VAULT_* env precedence."""
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = VaultConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.exists():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Vault config file {target} must contain a JSON object.")
        allowed = set(VaultConfig.__dataclass_fields__.keys())
        for key, value in payload.items():
            if key in allowed and key != "base_dir":
                setattr(cfg, key, value)
        cfg.config_file = str(target)

    env_db = os.environ.get("DNC_VAULT_DB_PATH", "").strip()
    if env_db:
        cfg.db_path = env_db
    env_backup = os.environ.get("DNC_VAULT_BACKUP_DIR", "").strip()
    if env_backup:
        cfg.backup_dir = env_backup

    cfg.validate()
    return cfg
