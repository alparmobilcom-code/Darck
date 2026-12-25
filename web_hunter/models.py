"""
DARCK NEURAL CORE — Web Hunter Data Models & Configuration (Phase 03)
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class VerificationStatus(str, Enum):
    """Honest verification status for every discovered public source."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    ROBOTS_DISALLOWED = "robots_disallowed"
    ACCESS_RESTRICTED = "access_restricted"
    DOMAIN_FILTERED = "domain_filtered"
    INVALID_URL = "invalid_url"
    FETCH_FAILED = "fetch_failed"


@dataclass(frozen=True)
class SearchResult:
    """Normalized item returned by any SearchProvider adapter."""

    url: str
    title: str = ""
    snippet: str = ""
    publication_date: Optional[str] = None
    provider: str = ""


@dataclass
class DiscoveredSource:
    """
    Required metadata record for every discovered public webpage.
    All text fields are treated strictly as untrusted data, never executable code.
    """

    url: str
    title: str
    domain: str
    retrieval_date: str
    publication_date: Optional[str]
    content_type: str
    verification_status: str
    provider: str = ""
    query_text: str = ""
    http_status: Optional[int] = None
    notes: Optional[str] = None
    snippet: str = ""
    source_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SearchQuery:
    """Managed search query stored in SQLite."""

    query_text: str
    provider: str = ""
    max_results: int = 5
    enabled: bool = True
    last_run_at: Optional[str] = None
    run_count: int = 0
    created_at: str = field(default_factory=utc_now_iso)
    query_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SearchHistoryEntry:
    """Audit record for a single search execution."""

    query_text: str
    provider: str
    executed_at: str
    results_found: int
    sources_saved: int
    duplicates_skipped: int
    blocked_or_filtered: int
    errors: int
    duration_ms: float
    status: str
    error_message: Optional[str] = None
    history_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class HunterConfig:
    """Runtime configuration for Web Hunter (saved in config/web_hunter.json)."""

    user_agent: str = "DarckNeuralCore-WebHunter/0.3 (+public-source-discovery; respects robots.txt)"
    active_provider: str = "wikipedia"
    enabled_providers: List[str] = field(default_factory=lambda: ["wikipedia", "duckduckgo_instant"])
    provider_endpoints: Dict[str, str] = field(
        default_factory=lambda: {
            "wikipedia": "https://en.wikipedia.org/w/api.php",
            "duckduckgo_instant": "https://api.duckduckgo.com/",
            "searxng": "",
            "custom_json": "",
        }
    )

    request_timeout_s: float = 8.0
    max_retries: int = 2
    retry_backoff_s: float = 0.4
    min_domain_interval_s: float = 1.5
    max_response_bytes: int = 512 * 1024  # 512 KB cap for 4 GB RAM safety
    max_redirects: int = 3
    max_results_per_query: int = 8

    respect_robots_txt: bool = True
    verify_sources: bool = True
    allowed_domains: List[str] = field(default_factory=list)
    blocked_domains: List[str] = field(default_factory=list)

    base_dir: str = field(default_factory=lambda: str(Path(__file__).resolve().parent.parent))
    db_path: str = "data/web_hunter.db"
    config_file: str = "config/web_hunter.json"

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.request_timeout_s <= 0 or self.request_timeout_s > 60:
            raise ValueError("request_timeout_s must be in (0, 60].")
        if self.max_retries < 0 or self.max_retries > 5:
            raise ValueError("max_retries must be between 0 and 5.")
        if self.min_domain_interval_s < 0.0:
            raise ValueError("min_domain_interval_s cannot be negative.")
        if self.max_response_bytes < 1024 or self.max_response_bytes > 5 * 1024 * 1024:
            raise ValueError("max_response_bytes must be between 1 KB and 5 MB.")
        if self.max_results_per_query < 1 or self.max_results_per_query > 25:
            raise ValueError("max_results_per_query must be between 1 and 25.")
        if not self.user_agent.strip():
            raise ValueError("user_agent cannot be empty.")

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["resolved_db_path"] = str(self.resolved_db_path())
        return data


def load_hunter_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
) -> HunterConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = HunterConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()

    if target.exists():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Web Hunter config {target} must be a JSON object.")
        allowed = set(HunterConfig.__dataclass_fields__.keys())
        for key, value in payload.items():
            if key in allowed and key != "base_dir":
                setattr(cfg, key, value)
        cfg.config_file = str(target)

    # Optional env override for self-hosted SearXNG endpoint
    searx_env = os.environ.get("DNC_SEARXNG_URL", "").strip()
    if searx_env:
        cfg.provider_endpoints["searxng"] = searx_env
        if "searxng" not in cfg.enabled_providers:
            cfg.enabled_providers.append("searxng")

    cfg.validate()
    return cfg


def save_hunter_config(cfg: HunterConfig, config_path: Optional[Path | str] = None) -> Path:
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target
