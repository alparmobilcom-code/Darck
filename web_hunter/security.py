"""
DARCK NEURAL CORE — URL Validation, Canonicalization & Domain Filtering (Phase 03)
Prevents SSRF (private/loopback/reserved IPs), blocks non-HTTP schemes, rejects embedded
credentials, and normalizes URLs for reliable duplicate detection.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from typing import Iterable, List, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Common analytics/tracking query parameters removed during canonicalization
_TRACKING_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "fbclid",
        "gclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "ref_src",
    }
)

_BLOCKED_HOSTNAMES = frozenset({"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"})


@dataclass(frozen=True)
class UrlValidationResult:
    valid: bool
    canonical_url: str = ""
    domain: str = ""
    reason: Optional[str] = None


def extract_domain(url: str) -> str:
    """Return lowercased hostname without port or leading 'www.'."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def _is_public_ip(ip_text: str) -> bool:
    ip = ipaddress.ip_address(ip_text)
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False
    return True


def canonicalize_url(raw_url: str) -> str:
    """Normalize a valid HTTP(S) URL for duplicate detection."""
    parts = urlsplit(raw_url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower().rstrip(".")

    port = parts.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None

    netloc = f"[{host}]" if ":" in host else host
    if port is not None:
        netloc = f"{netloc}:{port}"

    path = parts.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    filtered_query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in _TRACKING_PARAMS
    ]
    filtered_query.sort()
    query = urlencode(filtered_query, doseq=True)

    return urlunsplit((scheme, netloc, path, query, ""))


def validate_url(raw_url: str, resolve_dns: bool = False) -> UrlValidationResult:
    """
    Strictly validate a public HTTP(S) URL.
    Rejects non-http(s) schemes, embedded credentials, localhost, private/reserved IPs,
    and excessively long URLs.
    """
    if not raw_url or not isinstance(raw_url, str):
        return UrlValidationResult(valid=False, reason="URL is empty or invalid type.")

    url = raw_url.strip()
    if len(url) > 2048:
        return UrlValidationResult(valid=False, reason="URL exceeds maximum length (2048).")
    if any(ch in url for ch in ("\r", "\n", "\t", " ")):
        return UrlValidationResult(valid=False, reason="URL contains disallowed whitespace/control chars.")

    try:
        parts = urlsplit(url)
    except ValueError as exc:
        return UrlValidationResult(valid=False, reason=f"Malformed URL: {exc}")

    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        return UrlValidationResult(valid=False, reason=f"Disallowed URL scheme '{scheme or 'none'}'.")

    if parts.username is not None or parts.password is not None:
        return UrlValidationResult(valid=False, reason="URLs with embedded credentials are blocked.")

    hostname = (parts.hostname or "").lower().strip(".")
    if not hostname:
        return UrlValidationResult(valid=False, reason="URL is missing a hostname.")

    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith(".local") or hostname.endswith(".internal"):
        return UrlValidationResult(valid=False, reason=f"Local/internal host '{hostname}' is blocked.")

    # Direct IP literal check
    try:
        if not _is_public_ip(hostname):
            return UrlValidationResult(valid=False, reason=f"Non-public IP address '{hostname}' is blocked.")
    except ValueError:
        # Not an IP literal; verify it has a plausible domain format
        if "." not in hostname:
            return UrlValidationResult(valid=False, reason=f"Single-label hostname '{hostname}' is blocked.")
        if resolve_dns:
            try:
                infos = socket.getaddrinfo(hostname, parts.port or (443 if scheme == "https" else 80), type=socket.SOCK_STREAM)
            except socket.gaierror as exc:
                return UrlValidationResult(valid=False, reason=f"DNS resolution failed: {exc}")
            for info in infos:
                ip_addr = info[4][0]
                if not _is_public_ip(ip_addr):
                    return UrlValidationResult(
                        valid=False,
                        reason=f"Host '{hostname}' resolved to non-public IP '{ip_addr}'.",
                    )

    canonical = canonicalize_url(url)
    domain = extract_domain(canonical)
    return UrlValidationResult(valid=True, canonical_url=canonical, domain=domain)


def _domain_matches(domain: str, pattern: str) -> bool:
    pat = pattern.lower().strip().lstrip(".")
    if pat.startswith("www."):
        pat = pat[4:]
    return domain == pat or domain.endswith("." + pat)


class DomainFilter:
    """Applies configurable domain allowlist and denylist rules."""

    def __init__(
        self,
        allowed_domains: Optional[Iterable[str]] = None,
        blocked_domains: Optional[Iterable[str]] = None,
    ) -> None:
        self.allowed_domains: List[str] = self._normalize_list(allowed_domains)
        self.blocked_domains: List[str] = self._normalize_list(blocked_domains)

    @staticmethod
    def _normalize_list(items: Optional[Iterable[str]]) -> List[str]:
        if not items:
            return []
        cleaned: List[str] = []
        for item in items:
            val = str(item).strip().lower().lstrip(".")
            if val.startswith("www."):
                val = val[4:]
            if val and val not in cleaned:
                cleaned.append(val)
        return cleaned

    def is_allowed(self, domain: str) -> tuple[bool, Optional[str]]:
        dom = domain.lower().strip(".")
        if dom.startswith("www."):
            dom = dom[4:]
        for blocked in self.blocked_domains:
            if _domain_matches(dom, blocked):
                return False, f"Domain '{dom}' is in blocked_domains ({blocked})."
        if self.allowed_domains:
            if not any(_domain_matches(dom, allowed) for allowed in self.allowed_domains):
                return False, f"Domain '{dom}' is not in allowed_domains."
        return True, None
