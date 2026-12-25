"""
DARCK NEURAL CORE — Web Hunter Discovery Service (Phase 03)
Coordinates search provider execution, URL validation, domain filtering, duplicate detection,
robots.txt checks, safe metadata extraction, SQLite storage, history, and core events.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional

from core.event_bus import EventBus
from core.logging_system import StructuredLogger

from .extractor import extract_metadata
from .http_client import SafeHttpClient, TransportFn
from .models import (
    DiscoveredSource,
    HunterConfig,
    SearchHistoryEntry,
    SearchQuery,
    SearchResult,
    VerificationStatus,
    save_hunter_config,
    utc_now_iso,
)
from .providers import ProviderRegistry
from .robots import RobotsPolicyCache
from .security import DomainFilter, validate_url
from .storage import HunterStorage


class WebHunterService:
    """Modular public-source discovery service with strict safety guardrails."""

    def __init__(
        self,
        config: HunterConfig,
        storage: Optional[HunterStorage] = None,
        providers: Optional[ProviderRegistry] = None,
        transport: Optional[TransportFn] = None,
        event_bus: Optional[EventBus] = None,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.config = config
        self.config.validate()
        self.storage = storage if storage is not None else HunterStorage(config.resolved_db_path())
        owns_storage = storage is None
        try:
            self.providers = providers if providers is not None else ProviderRegistry.from_config(config)
            self.event_bus = event_bus
            self.logger = logger

            self.http_client = SafeHttpClient(
                user_agent=config.user_agent,
                timeout_s=config.request_timeout_s,
                max_retries=config.max_retries,
                retry_backoff_s=config.retry_backoff_s,
                min_domain_interval_s=config.min_domain_interval_s,
                max_response_bytes=config.max_response_bytes,
                max_redirects=config.max_redirects,
                transport=transport,
            )
            self.domain_filter = DomainFilter(
                allowed_domains=config.allowed_domains,
                blocked_domains=config.blocked_domains,
            )
            self.robots = RobotsPolicyCache(
                user_agent=config.user_agent,
                fetcher=self._fetch_robots_txt,
            )
        except Exception:
            if owns_storage:
                self.storage.close()
            raise

    def _fetch_robots_txt(self, robots_url: str) -> tuple[Optional[int], str]:
        res = self.http_client.fetch(robots_url, crawl_delay_s=0.0)
        return res.status, res.body_text

    def _log(self, level: str, message: str, error: Optional[BaseException] = None, **ctx: Any) -> None:
        if self.logger is not None:
            self.logger.log(level, "web_hunter", message, context=ctx, error=error)

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        if self.event_bus is not None:
            self.event_bus.publish(topic, payload, source="web_hunter")

    # ---------------- Query Management ----------------

    def add_query(self, query_text: str, provider: str = "", max_results: Optional[int] = None) -> SearchQuery:
        chosen_provider = provider.strip() or self.config.active_provider
        limit = max_results if max_results is not None else self.config.max_results_per_query
        q = self.storage.add_query(query_text=query_text, provider=chosen_provider, max_results=limit)
        self._emit("hunter.query_saved", {"query_id": q.query_id, "query": q.query_text, "provider": q.provider})
        return q

    def list_queries(self) -> List[Dict[str, Any]]:
        return [q.to_dict() for q in self.storage.list_queries()]

    def delete_query(self, query_id: int) -> bool:
        return self.storage.delete_query(query_id)

    # ---------------- Discovery Pipeline ----------------

    def run_search(
        self,
        query_text: str,
        provider_name: Optional[str] = None,
        max_results: Optional[int] = None,
        verify: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """
        Execute a public search query safely:
        validate URL -> filter domain -> dedup -> robots.txt -> safe GET metadata -> store.
        """
        cleaned_query = query_text.strip()
        if not cleaned_query:
            raise ValueError("Search query cannot be empty.")

        chosen_provider_name = (provider_name or self.config.active_provider).strip()
        provider = self.providers.get(chosen_provider_name)
        if provider is None:
            raise ValueError(f"Unknown search provider '{chosen_provider_name}'.")
        if not provider.is_configured():
            raise ValueError(f"Search provider '{chosen_provider_name}' is not configured.")

        limit = max(1, min(max_results or self.config.max_results_per_query, 25))
        do_verify = self.config.verify_sources if verify is None else verify
        started = time.perf_counter()

        saved_sources: List[DiscoveredSource] = []
        duplicates = 0
        blocked = 0
        errors = 0
        results: List[SearchResult] = []
        status_label = "completed"
        err_msg: Optional[str] = None

        self._log("INFO", f"Starting public search: '{cleaned_query}'", provider=chosen_provider_name, max_results=limit)

        try:
            results = provider.search(cleaned_query, limit, self.http_client)
        except Exception as exc:
            status_label = "failed"
            err_msg = f"{type(exc).__name__}: {exc}"
            errors += 1
            self._log("ERROR", f"Search provider '{chosen_provider_name}' failed", error=exc, query=cleaned_query)

        if results:
            for item in results:
                outcome = self._process_candidate(item, cleaned_query, chosen_provider_name, do_verify)
                kind = outcome["kind"]
                if kind == "duplicate":
                    duplicates += 1
                elif kind == "saved":
                    saved_sources.append(outcome["source"])
                elif kind == "blocked":
                    blocked += 1
                    saved_sources.append(outcome["source"])
                elif kind == "error":
                    errors += 1
                    if outcome.get("source") is not None:
                        saved_sources.append(outcome["source"])

        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        self.storage.add_query(cleaned_query, provider=chosen_provider_name, max_results=limit)
        self.storage.mark_query_ran(cleaned_query)

        history = self.storage.add_history(
            SearchHistoryEntry(
                query_text=cleaned_query,
                provider=chosen_provider_name,
                executed_at=utc_now_iso(),
                results_found=len(results),
                sources_saved=len([s for s in saved_sources if s.verification_status == VerificationStatus.VERIFIED.value]),
                duplicates_skipped=duplicates,
                blocked_or_filtered=blocked,
                errors=errors,
                duration_ms=duration_ms,
                status=status_label,
                error_message=err_msg,
            )
        )

        self._emit(
            "hunter.search_completed",
            {
                "query": cleaned_query,
                "provider": chosen_provider_name,
                "results_found": len(results),
                "saved_records": len(saved_sources),
                "duplicates_skipped": duplicates,
                "blocked_or_filtered": blocked,
                "status": status_label,
            },
        )
        return {
            "history": history.to_dict(),
            "sources": [s.to_dict() for s in saved_sources],
            "stats": self.storage.stats(),
        }

    def _process_candidate(
        self,
        item: SearchResult,
        query_text: str,
        provider_name: str,
        do_verify: bool,
    ) -> Dict[str, Any]:
        # 1. URL validation & SSRF protection
        url_check = validate_url(item.url)
        if not url_check.valid:
            self._log("WARNING", f"Skipped invalid/unsafe URL: {item.url}", reason=url_check.reason)
            return {"kind": "blocked", "source": DiscoveredSource(
                url=item.url[:500],
                title=item.title or "Invalid URL",
                domain="invalid",
                retrieval_date=utc_now_iso(),
                publication_date=item.publication_date,
                content_type="unknown",
                verification_status=VerificationStatus.INVALID_URL.value,
                provider=provider_name,
                query_text=query_text,
                notes=url_check.reason,
            )}

        canonical = url_check.canonical_url
        domain = url_check.domain

        # 2. Duplicate URL detection
        if self.storage.has_url(canonical):
            return {"kind": "duplicate"}

        # 3. Domain allowlist/denylist check
        allowed, dom_reason = self.domain_filter.is_allowed(domain)
        if not allowed:
            src = DiscoveredSource(
                url=canonical,
                title=item.title or domain,
                domain=domain,
                retrieval_date=utc_now_iso(),
                publication_date=item.publication_date,
                content_type="unknown",
                verification_status=VerificationStatus.DOMAIN_FILTERED.value,
                provider=provider_name,
                query_text=query_text,
                notes=dom_reason,
                snippet=item.snippet,
            )
            self.storage.save_source(src)
            return {"kind": "blocked", "source": src}

        # 4. robots.txt compliance check
        crawl_delay: Optional[float] = None
        if self.config.respect_robots_txt:
            robots_res = self.robots.check(canonical)
            crawl_delay = robots_res.crawl_delay_s
            if not robots_res.allowed:
                src = DiscoveredSource(
                    url=canonical,
                    title=item.title or domain,
                    domain=domain,
                    retrieval_date=utc_now_iso(),
                    publication_date=item.publication_date,
                    content_type="unknown",
                    verification_status=VerificationStatus.ROBOTS_DISALLOWED.value,
                    provider=provider_name,
                    query_text=query_text,
                    notes=robots_res.reason,
                    snippet=item.snippet,
                )
                self.storage.save_source(src)
                self._log("INFO", f"Respected robots.txt disallow for {canonical}")
                return {"kind": "blocked", "source": src}

        # 5. Optional public metadata verification fetch (read-only, untrusted data)
        if not do_verify:
            src = DiscoveredSource(
                url=canonical,
                title=item.title or domain,
                domain=domain,
                retrieval_date=utc_now_iso(),
                publication_date=item.publication_date,
                content_type="text/html",
                verification_status=VerificationStatus.UNVERIFIED.value,
                provider=provider_name,
                query_text=query_text,
                snippet=item.snippet,
            )
            inserted, saved = self.storage.save_source(src)
            return {"kind": "saved" if inserted else "duplicate", "source": saved}

        res = self.http_client.fetch(canonical, crawl_delay_s=crawl_delay)
        if res.access_restricted:
            src = DiscoveredSource(
                url=canonical,
                title=item.title or domain,
                domain=domain,
                retrieval_date=utc_now_iso(),
                publication_date=item.publication_date,
                content_type=res.content_type or "unknown",
                verification_status=VerificationStatus.ACCESS_RESTRICTED.value,
                provider=provider_name,
                query_text=query_text,
                http_status=res.status,
                notes=res.error or "Access restricted (not bypassed).",
                snippet=item.snippet,
            )
            self.storage.save_source(src)
            return {"kind": "blocked", "source": src}

        if not res.ok:
            src = DiscoveredSource(
                url=canonical,
                title=item.title or domain,
                domain=domain,
                retrieval_date=utc_now_iso(),
                publication_date=item.publication_date,
                content_type=res.content_type or "unknown",
                verification_status=VerificationStatus.FETCH_FAILED.value,
                provider=provider_name,
                query_text=query_text,
                http_status=res.status,
                notes=res.error,
                snippet=item.snippet,
            )
            self.storage.save_source(src)
            return {"kind": "error", "source": src}

        # Safe untrusted HTML metadata extraction (never executes scripts!)
        title = item.title or domain
        pub_date = item.publication_date
        notes: Optional[str] = None
        v_status = VerificationStatus.VERIFIED.value

        if "html" in (res.content_type or "").lower() or res.body_text.lstrip().startswith("<"):
            meta = extract_metadata(res.body_text)
            if meta.title:
                title = meta.title
            if meta.publication_date:
                pub_date = meta.publication_date
            if meta.paywall_detected:
                v_status = VerificationStatus.ACCESS_RESTRICTED.value
                notes = "Paywall/subscription notice detected — content not bypassed."
            elif meta.noindex_or_noarchive:
                notes = "Page includes robots noindex/noarchive meta directive."

        src = DiscoveredSource(
            url=canonical,
            title=title,
            domain=domain,
            retrieval_date=utc_now_iso(),
            publication_date=pub_date,
            content_type=res.content_type or "text/html",
            verification_status=v_status,
            provider=provider_name,
            query_text=query_text,
            http_status=res.status,
            notes=notes,
            snippet=item.snippet,
        )
        inserted, saved = self.storage.save_source(src)
        kind = "blocked" if v_status == VerificationStatus.ACCESS_RESTRICTED.value else ("saved" if inserted else "duplicate")
        return {"kind": kind, "source": saved}

    # ---------------- Inspection & Config Updates ----------------

    def update_config(
        self,
        active_provider: Optional[str] = None,
        allowed_domains: Optional[List[str]] = None,
        blocked_domains: Optional[List[str]] = None,
        respect_robots_txt: Optional[bool] = None,
        min_domain_interval_s: Optional[float] = None,
        persist: bool = True,
    ) -> Dict[str, Any]:
        with self._lock:
            if active_provider is not None:
                if self.providers.get(active_provider) is None:
                    raise ValueError(f"Unknown provider '{active_provider}'.")
                self.config.active_provider = active_provider
            if allowed_domains is not None:
                self.config.allowed_domains = [d.strip() for d in allowed_domains if d.strip()]
            if blocked_domains is not None:
                self.config.blocked_domains = [d.strip() for d in blocked_domains if d.strip()]
            if respect_robots_txt is not None:
                self.config.respect_robots_txt = bool(respect_robots_txt)
            if min_domain_interval_s is not None:
                self.config.min_domain_interval_s = max(0.0, float(min_domain_interval_s))
            self.config.validate()
            self.domain_filter = DomainFilter(
                allowed_domains=self.config.allowed_domains,
                blocked_domains=self.config.blocked_domains,
            )
            if persist:
                save_hunter_config(self.config)
        return self.config.to_public_dict()

    def status(self) -> Dict[str, Any]:
        return {
            "active_provider": self.config.active_provider,
            "providers": self.providers.list_providers(),
            "respect_robots_txt": self.config.respect_robots_txt,
            "min_domain_interval_s": self.config.min_domain_interval_s,
            "request_timeout_s": self.config.request_timeout_s,
            "max_retries": self.config.max_retries,
            "allowed_domains": list(self.config.allowed_domains),
            "blocked_domains": list(self.config.blocked_domains),
            "stats": self.storage.stats(),
        }

    def close(self) -> None:
        self.storage.close()
