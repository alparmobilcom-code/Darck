"""
DARCK NEURAL CORE — Configurable Search Provider Adapter Architecture (Phase 03)
Uses official public JSON APIs (no CAPTCHA bypass, no anti-bot evasion, no scraping tricks).
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from .http_client import SafeHttpClient
from .models import HunterConfig, SearchResult

_TAG_STRIP_RE = re.compile(r"<[^>]+>")


def _strip_html_tags(text: str) -> str:
    return re.sub(r"\s+", " ", _TAG_STRIP_RE.sub("", text or "")).strip()


class SearchProvider(ABC):
    """Abstract adapter interface for public search providers."""

    name: str
    display_name: str
    description: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if this provider has all required configuration."""

    @abstractmethod
    def search(self, query: str, max_results: int, http_client: SafeHttpClient) -> List[SearchResult]:
        """Execute a public search query and return normalized SearchResult items."""

    def to_info(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "configured": self.is_configured(),
        }


class WikipediaSearchProvider(SearchProvider):
    """Official MediaWiki public search API (structured JSON, open public knowledge)."""

    name = "wikipedia"
    display_name = "Wikipedia API"
    description = "Public MediaWiki Action API returning structured encyclopedic results."

    def __init__(self, endpoint: str = "https://en.wikipedia.org/w/api.php") -> None:
        self.endpoint = endpoint.strip()

    def is_configured(self) -> bool:
        return bool(self.endpoint)

    def search(self, query: str, max_results: int, http_client: SafeHttpClient) -> List[SearchResult]:
        params = urlencode(
            {
                "action": "query",
                "list": "search",
                "format": "json",
                "srlimit": str(max(1, min(max_results, 20))),
                "srsearch": query,
            }
        )
        res = http_client.fetch(f"{self.endpoint}?{params}")
        if not res.ok:
            raise RuntimeError(res.error or f"Wikipedia search failed (HTTP {res.status}).")
        data = json.loads(res.body_text)
        items = data.get("query", {}).get("search", [])
        out: List[SearchResult] = []
        base_article_url = self.endpoint.split("/w/api.php")[0] + "/wiki/"
        for item in items[:max_results]:
            title = str(item.get("title", "")).strip()
            if not title:
                continue
            slug = title.replace(" ", "_")
            out.append(
                SearchResult(
                    url=f"{base_article_url}{slug}",
                    title=title,
                    snippet=_strip_html_tags(str(item.get("snippet", ""))),
                    publication_date=str(item.get("timestamp", ""))[:10] or None,
                    provider=self.name,
                )
            )
        return out


class DuckDuckGoInstantProvider(SearchProvider):
    """Official DuckDuckGo Instant Answer public JSON API (no HTML scraping)."""

    name = "duckduckgo_instant"
    display_name = "DuckDuckGo Instant API"
    description = "Official DuckDuckGo Instant Answer JSON endpoint for topic links."

    def __init__(self, endpoint: str = "https://api.duckduckgo.com/") -> None:
        self.endpoint = endpoint.strip()

    def is_configured(self) -> bool:
        return bool(self.endpoint)

    def search(self, query: str, max_results: int, http_client: SafeHttpClient) -> List[SearchResult]:
        params = urlencode({"q": query, "format": "json", "no_html": "1", "skip_disambig": "1"})
        res = http_client.fetch(f"{self.endpoint}?{params}")
        if not res.ok:
            raise RuntimeError(res.error or f"DuckDuckGo API failed (HTTP {res.status}).")
        data = json.loads(res.body_text)
        out: List[SearchResult] = []

        abs_url = str(data.get("AbstractURL", "")).strip()
        if abs_url:
            out.append(
                SearchResult(
                    url=abs_url,
                    title=str(data.get("Heading", "")).strip(),
                    snippet=str(data.get("AbstractText", "")).strip()[:280],
                    provider=self.name,
                )
            )

        for topic in data.get("RelatedTopics", []):
            if len(out) >= max_results:
                break
            if isinstance(topic, dict) and topic.get("FirstURL"):
                out.append(
                    SearchResult(
                        url=str(topic["FirstURL"]).strip(),
                        title=str(topic.get("Text", "")).split(" - ")[0][:160],
                        snippet=str(topic.get("Text", "")).strip()[:280],
                        provider=self.name,
                    )
                )
            elif isinstance(topic, dict) and isinstance(topic.get("Topics"), list):
                for sub in topic["Topics"]:
                    if len(out) >= max_results:
                        break
                    if isinstance(sub, dict) and sub.get("FirstURL"):
                        out.append(
                            SearchResult(
                                url=str(sub["FirstURL"]).strip(),
                                title=str(sub.get("Text", "")).split(" - ")[0][:160],
                                snippet=str(sub.get("Text", "")).strip()[:280],
                                provider=self.name,
                            )
                        )
        return out[:max_results]


class SearXNGProvider(SearchProvider):
    """Configurable SearXNG JSON instance adapter (user-supplied endpoint or DNC_SEARXNG_URL)."""

    name = "searxng"
    display_name = "SearXNG JSON"
    description = "Self-hosted or configured public SearXNG instance with format=json."

    def __init__(self, endpoint: str = "") -> None:
        self.endpoint = endpoint.strip().rstrip("/")

    def is_configured(self) -> bool:
        return bool(self.endpoint)

    def search(self, query: str, max_results: int, http_client: SafeHttpClient) -> List[SearchResult]:
        if not self.endpoint:
            raise RuntimeError("SearXNG endpoint is not configured.")
        params = urlencode({"q": query, "format": "json"})
        search_url = f"{self.endpoint}/search?{params}" if not self.endpoint.endswith("/search") else f"{self.endpoint}?{params}"
        res = http_client.fetch(search_url)
        if not res.ok:
            raise RuntimeError(res.error or f"SearXNG failed (HTTP {res.status}).")
        data = json.loads(res.body_text)
        out: List[SearchResult] = []
        for item in data.get("results", [])[:max_results]:
            url = str(item.get("url", "")).strip()
            if not url:
                continue
            out.append(
                SearchResult(
                    url=url,
                    title=str(item.get("title", "")).strip(),
                    snippet=str(item.get("content", "")).strip()[:280],
                    publication_date=str(item.get("publishedDate") or "")[:19] or None,
                    provider=self.name,
                )
            )
        return out


class CustomJSONProvider(SearchProvider):
    """Generic configurable JSON search API expecting {'results': [{'url', 'title', 'snippet', 'published_date'}]}."""

    name = "custom_json"
    display_name = "Custom JSON Endpoint"
    description = "Adapter for any user-configured public JSON search endpoint."

    def __init__(self, endpoint: str = "") -> None:
        self.endpoint = endpoint.strip()

    def is_configured(self) -> bool:
        return bool(self.endpoint)

    def search(self, query: str, max_results: int, http_client: SafeHttpClient) -> List[SearchResult]:
        if not self.endpoint:
            raise RuntimeError("Custom JSON endpoint is not configured.")
        sep = "&" if "?" in self.endpoint else "?"
        params = urlencode({"q": query, "limit": str(max_results)})
        res = http_client.fetch(f"{self.endpoint}{sep}{params}")
        if not res.ok:
            raise RuntimeError(res.error or f"Custom JSON provider failed (HTTP {res.status}).")
        data = json.loads(res.body_text)
        items = data.get("results", []) if isinstance(data, dict) else []
        out: List[SearchResult] = []
        for item in items[:max_results]:
            if not isinstance(item, dict) or not item.get("url"):
                continue
            out.append(
                SearchResult(
                    url=str(item["url"]).strip(),
                    title=str(item.get("title", "")).strip(),
                    snippet=str(item.get("snippet", "")).strip()[:280],
                    publication_date=str(item.get("published_date") or "")[:19] or None,
                    provider=self.name,
                )
            )
        return out


class ProviderRegistry:
    """Manages registered SearchProvider adapters."""

    def __init__(self) -> None:
        self._providers: Dict[str, SearchProvider] = {}

    def register(self, provider: SearchProvider) -> None:
        self._providers[provider.name] = provider

    def get(self, name: str) -> Optional[SearchProvider]:
        return self._providers.get(name)

    def list_providers(self) -> List[Dict[str, Any]]:
        return [p.to_info() for p in self._providers.values()]

    @classmethod
    def from_config(cls, config: HunterConfig) -> "ProviderRegistry":
        reg = cls()
        ep = config.provider_endpoints
        reg.register(WikipediaSearchProvider(endpoint=ep.get("wikipedia", "https://en.wikipedia.org/w/api.php")))
        reg.register(DuckDuckGoInstantProvider(endpoint=ep.get("duckduckgo_instant", "https://api.duckduckgo.com/")))
        reg.register(SearXNGProvider(endpoint=ep.get("searxng", "")))
        reg.register(CustomJSONProvider(endpoint=ep.get("custom_json", "")))
        return reg
