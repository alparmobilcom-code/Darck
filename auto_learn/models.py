"""
DARCK NEURAL CORE — Auto Learn Data Models & Configuration (Phase 07)
Controlled collection, processing, validation and storage of permitted PUBLIC information.
This subsystem NEVER retrains or modifies the underlying AI model.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def utc_today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


@dataclass
class LearningConfig:
    """Runtime configuration for Auto Learn (saved in config/auto_learn.json)."""

    db_path: str = "data/auto_learn.db"
    config_file: str = "config/auto_learn.json"

    # User-controlled scheduling
    scheduling_enabled: bool = False
    paused: bool = False
    interval_minutes: int = 60
    operating_hours_enabled: bool = True
    start_hour: int = 8
    end_hour: int = 22
    allowed_weekdays: List[int] = field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6])
    max_topics_per_cycle: int = 2
    require_topic_approval: bool = True

    # Daily resource & network limits (4 GB RAM / polite public-source footprint)
    max_runs_per_day: int = 12
    max_docs_per_day: int = 12
    max_requests_per_day: int = 40
    max_bytes_per_day: int = 4 * 1024 * 1024
    max_vault_items_per_day: int = 40
    max_requests_per_run: int = 8
    max_bytes_per_run: int = 1024 * 1024
    max_results_per_topic: int = 5
    min_quality_score: float = 0.50
    trusted_domains: List[str] = field(
        default_factory=lambda: ["wikipedia.org", "arxiv.org", "docs.python.org", "ietf.org", "w3.org"]
    )

    base_dir: str = field(default_factory=lambda: str(Path(__file__).resolve().parent.parent))

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.interval_minutes < 1 or self.interval_minutes > 1440:
            raise ValueError("interval_minutes must be between 1 and 1440.")
        for h in (self.start_hour, self.end_hour):
            if not isinstance(h, int) or h < 0 or h > 23:
                raise ValueError("Operating hours must be integers in 0..23.")
        self.allowed_weekdays = sorted({int(d) for d in self.allowed_weekdays if 0 <= int(d) <= 6})
        if not self.allowed_weekdays:
            raise ValueError("At least one allowed weekday (0=Mon..6=Sun) is required.")
        if self.max_topics_per_cycle < 1 or self.max_topics_per_cycle > 10:
            raise ValueError("max_topics_per_cycle must be between 1 and 10.")
        for name in (
            "max_runs_per_day", "max_docs_per_day", "max_requests_per_day",
            "max_bytes_per_day", "max_vault_items_per_day", "max_requests_per_run",
            "max_bytes_per_run", "max_results_per_topic",
        ):
            if int(getattr(self, name)) < 1:
                raise ValueError(f"{name} must be positive.")
        if self.max_results_per_topic > 25:
            raise ValueError("max_results_per_topic must be <= 25.")
        if not (0.0 <= float(self.min_quality_score) <= 1.0):
            raise ValueError("min_quality_score must be between 0.0 and 1.0.")
        self.trusted_domains = [d.strip().lower().lstrip(".") for d in self.trusted_domains if str(d).strip()]

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["resolved_db_path"] = str(self.resolved_db_path())
        return data


def load_learning_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
) -> LearningConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = LearningConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.exists():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Auto Learn config {target} must be a JSON object.")
        allowed = set(LearningConfig.__dataclass_fields__.keys())
        for key, value in payload.items():
            if key in allowed and key != "base_dir":
                setattr(cfg, key, value)
        cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_learning_config(cfg: LearningConfig, config_path: Optional[Path | str] = None) -> Path:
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
class ResearchTopic:
    """User-approved research topic scheduled for periodic public-source discovery."""

    query: str
    approved: bool = False
    approved_by: str = ""
    approved_at: Optional[str] = None
    category: str = "research"
    tags: List[str] = field(default_factory=list)
    interval_minutes: int = 120
    max_results: int = 5
    enabled: bool = True
    last_run_at: Optional[str] = None
    run_count: int = 0
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    topic_id: Optional[int] = None

    def validate(self) -> None:
        q = str(self.query or "").strip()
        if len(q) < 2 or len(q) > 240:
            raise ValueError("Research topic query must be 2..240 characters.")
        self.query = q
        if self.approved and not str(self.approved_by or "").strip():
            raise ValueError("Approved topics require an explicit approved_by user.")
        if self.interval_minutes < 1 or self.interval_minutes > 1440:
            raise ValueError("Topic interval_minutes must be between 1 and 1440.")
        if self.max_results < 1 or self.max_results > 25:
            raise ValueError("Topic max_results must be between 1 and 25.")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class LearningRun:
    """Audit record for a single learning cycle (real activity, never simulated)."""

    topic_id: Optional[int]
    query: str
    trigger: str
    started_at: str = field(default_factory=utc_now_iso)
    finished_at: Optional[str] = None
    status: str = "running"
    discovered: int = 0
    accepted: int = 0
    duplicates: int = 0
    blocked: int = 0
    quality_rejected: int = 0
    processed: int = 0
    vault_items: int = 0
    bytes_downloaded: int = 0
    requests_made: int = 0
    duration_ms: float = 0.0
    message: str = ""
    error: Optional[str] = None
    run_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class LearnedItem:
    """Persisted record of one successfully processed public document."""

    run_id: int
    url: str
    canonical_url: str
    domain: str
    title: str
    quality_score: float
    quality_grade: str
    verification_status: str
    content_hash: str
    doc_id: Optional[int] = None
    vault_items_created: int = 0
    summary: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    item_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DailyUsage:
    """Resource & network usage for one UTC day."""

    day: str
    requests: int = 0
    bytes_downloaded: int = 0
    documents: int = 0
    vault_items: int = 0
    runs: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def is_within_operating_hours(
    cfg: LearningConfig,
    now: Optional[datetime] = None,
) -> Tuple[bool, str]:
    """Check configured operating hours and weekdays (supports overnight windows)."""
    current = now or datetime.now(timezone.utc)
    if not cfg.operating_hours_enabled:
        return True, "operating_hours_disabled"
    weekday = current.weekday()  # Mon=0..Sun=6
    if weekday not in cfg.allowed_weekdays:
        return False, f"weekday_{weekday}_not_allowed"
    hour = current.hour
    start, end = cfg.start_hour, cfg.end_hour
    if start == end:
        return True, "24h_window"
    if start < end:
        inside = start <= hour < end
    else:
        inside = hour >= start or hour < end
    return inside, ("inside_operating_hours" if inside else f"outside_operating_hours_{hour:02d}h")
