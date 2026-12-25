"""
DARCK NEURAL CORE — Safe Rate-Limited HTTP Client (Phase 03)
Enforces timeouts, per-domain rate limiting, bounded retries, response size caps,
and safe redirect validation. Never bypasses auth, paywalls, or access controls.
"""

from __future__ import annotations

import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Dict, Optional
from urllib.parse import urljoin

from .security import extract_domain, validate_url

_RETRYABLE_HTTP_STATUS = frozenset({429, 500, 502, 503, 504})
_RESTRICTED_HTTP_STATUS = frozenset({401, 402, 403, 407, 451})


@dataclass
class HttpFetchResult:
    url: str
    final_url: str
    status: Optional[int]
    content_type: str
    body_text: str
    bytes_read: int
    ok: bool
    access_restricted: bool = False
    error: Optional[str] = None
    attempts: int = 1


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Disable automatic redirects so every redirect hop is re-validated against SSRF rules."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class DomainRateLimiter:
    """Thread-safe minimum interval limiter per domain."""

    def __init__(self, min_interval_s: float = 1.5) -> None:
        self._min_interval_s = max(0.0, min_interval_s)
        self._lock = threading.Lock()
        self._last_request: Dict[str, float] = {}

    def wait(self, domain: str, override_interval_s: Optional[float] = None) -> None:
        interval = self._min_interval_s
        if override_interval_s is not None:
            interval = max(interval, override_interval_s)
        if interval <= 0.0:
            return

        with self._lock:
            now = time.monotonic()
            last = self._last_request.get(domain, 0.0)
            wait_s = (last + interval) - now
            if wait_s > 0:
                self._last_request[domain] = now + wait_s
            else:
                self._last_request[domain] = now
                wait_s = 0.0
        if wait_s > 0:
            time.sleep(wait_s)


# Signature for pluggable transport (makes automated mocked testing deterministic & offline)
TransportFn = Callable[[str, str, float, int], HttpFetchResult]


class SafeHttpClient:
    """Public-only HTTP GET client with rate limiting, retries, and strict safety bounds."""

    def __init__(
        self,
        user_agent: str,
        timeout_s: float = 8.0,
        max_retries: int = 2,
        retry_backoff_s: float = 0.4,
        min_domain_interval_s: float = 1.5,
        max_response_bytes: int = 512 * 1024,
        max_redirects: int = 3,
        transport: Optional[TransportFn] = None,
    ) -> None:
        self.user_agent = user_agent
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.retry_backoff_s = retry_backoff_s
        self.max_response_bytes = max_response_bytes
        self.max_redirects = max_redirects
        self._limiter = DomainRateLimiter(min_interval_s=min_domain_interval_s)
        self._transport = transport
        self._opener = urllib.request.build_opener(_NoRedirectHandler())

    def fetch(
        self,
        url: str,
        crawl_delay_s: Optional[float] = None,
        resolve_dns: bool = False,
    ) -> HttpFetchResult:
        """Fetch a public HTTP(S) resource safely with bounded retries and redirect validation."""
        current_url = url
        redirects_used = 0
        total_attempts = 0

        while True:
            check = validate_url(current_url, resolve_dns=resolve_dns and self._transport is None)
            if not check.valid:
                return HttpFetchResult(
                    url=url,
                    final_url=current_url,
                    status=None,
                    content_type="",
                    body_text="",
                    bytes_read=0,
                    ok=False,
                    error=f"Blocked unsafe URL: {check.reason}",
                    attempts=total_attempts or 1,
                )

            domain = extract_domain(current_url)
            self._limiter.wait(domain, override_interval_s=crawl_delay_s)

            result = self._fetch_with_retries(current_url)
            total_attempts += result.attempts
            result.url = url
            result.attempts = total_attempts

            # Handle safe manual redirect following
            if result.status in (301, 302, 303, 307, 308) and result.error and result.error.startswith("REDIRECT:"):
                if redirects_used >= self.max_redirects:
                    result.ok = False
                    result.error = f"Too many redirects (max {self.max_redirects})."
                    return result
                target = urljoin(current_url, result.error[len("REDIRECT:"):].strip())
                redirects_used += 1
                current_url = target
                continue

            return result

    def _fetch_with_retries(self, url: str) -> HttpFetchResult:
        last_result: Optional[HttpFetchResult] = None
        for attempt in range(1, self.max_retries + 2):
            if self._transport is not None:
                res = self._transport(url, self.user_agent, self.timeout_s, self.max_response_bytes)
                res.attempts = attempt
            else:
                res = self._urllib_get(url, attempt)

            last_result = res
            if res.ok or res.access_restricted:
                return res
            if res.status in (301, 302, 303, 307, 308):
                return res
            if res.status is not None and res.status not in _RETRYABLE_HTTP_STATUS:
                # Never retry 400/404/401/403 etc.
                return res
            if attempt <= self.max_retries and self.retry_backoff_s > 0:
                time.sleep(self.retry_backoff_s * attempt)

        assert last_result is not None
        return last_result

    def _urllib_get(self, url: str, attempt: int) -> HttpFetchResult:
        req = urllib.request.Request(
            url=url,
            method="GET",
            headers={
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/json,text/plain;q=0.9,*/*;q=0.2",
                "Accept-Encoding": "identity",
            },
        )
        try:
            with self._opener.open(req, timeout=self.timeout_s) as resp:
                status = getattr(resp, "status", 200)
                raw_ct = resp.headers.get("Content-Type", "")
                content_type = raw_ct.split(";")[0].strip().lower()
                charset = "utf-8"
                if "charset=" in raw_ct.lower():
                    charset = raw_ct.lower().split("charset=", 1)[1].split(";")[0].strip() or "utf-8"
                raw = resp.read(self.max_response_bytes)
                try:
                    text = raw.decode(charset, errors="replace")
                except LookupError:
                    text = raw.decode("utf-8", errors="replace")
                return HttpFetchResult(
                    url=url,
                    final_url=url,
                    status=status,
                    content_type=content_type,
                    body_text=text,
                    bytes_read=len(raw),
                    ok=200 <= status < 300,
                    attempts=attempt,
                )
        except urllib.error.HTTPError as exc:
            status = exc.code
            if status in (301, 302, 303, 307, 308):
                loc = exc.headers.get("Location", "")
                return HttpFetchResult(
                    url=url,
                    final_url=url,
                    status=status,
                    content_type="",
                    body_text="",
                    bytes_read=0,
                    ok=False,
                    error=f"REDIRECT:{loc}",
                    attempts=attempt,
                )
            restricted = status in _RESTRICTED_HTTP_STATUS
            return HttpFetchResult(
                url=url,
                final_url=url,
                status=status,
                content_type="",
                body_text="",
                bytes_read=0,
                ok=False,
                access_restricted=restricted,
                error=f"HTTP {status}: {exc.reason}",
                attempts=attempt,
            )
        except Exception as exc:
            return HttpFetchResult(
                url=url,
                final_url=url,
                status=None,
                content_type="",
                body_text="",
                bytes_read=0,
                ok=False,
                error=f"{type(exc).__name__}: {exc}",
                attempts=attempt,
            )
