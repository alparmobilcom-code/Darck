"""DARCK NEURAL CORE — Web Hunter Package (Phase 03)."""

from .extractor import ExtractedMetadata, extract_metadata
from .http_client import HttpFetchResult, SafeHttpClient
from .models import (
    DiscoveredSource,
    HunterConfig,
    SearchHistoryEntry,
    SearchQuery,
    SearchResult,
    VerificationStatus,
    load_hunter_config,
    save_hunter_config,
)
from .module import WebHunterModule
from .providers import (
    CustomJSONProvider,
    DuckDuckGoInstantProvider,
    ProviderRegistry,
    SearchProvider,
    SearXNGProvider,
    WikipediaSearchProvider,
)
from .robots import RobotsCheckResult, RobotsPolicyCache
from .security import (
    DomainFilter,
    canonicalize_url,
    extract_domain,
    validate_url,
)
from .service import WebHunterService
from .storage import HunterStorage

__all__ = [
    "CustomJSONProvider",
    "DiscoveredSource",
    "DomainFilter",
    "DuckDuckGoInstantProvider",
    "ExtractedMetadata",
    "HttpFetchResult",
    "HunterConfig",
    "HunterStorage",
    "ProviderRegistry",
    "RobotsCheckResult",
    "RobotsPolicyCache",
    "SafeHttpClient",
    "SearchHistoryEntry",
    "SearchProvider",
    "SearchQuery",
    "SearchResult",
    "SearXNGProvider",
    "VerificationStatus",
    "WebHunterModule",
    "WebHunterService",
    "WikipediaSearchProvider",
    "canonicalize_url",
    "extract_domain",
    "extract_metadata",
    "load_hunter_config",
    "save_hunter_config",
    "validate_url",
]
