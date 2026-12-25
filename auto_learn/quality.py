"""
DARCK NEURAL CORE — Source Quality Evaluation (Phase 07)
Deterministic, conservative scoring of public sources. Never executes downloaded content,
never bypasses website restrictions, and treats every fetched document as untrusted data.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from web_hunter.security import DomainFilter, validate_url

_BLOCKED_VERIFICATION = frozenset(
    {
        "robots_disallowed",
        "access_restricted",
        "domain_filtered",
        "invalid_url",
        "fetch_failed",
    }
)
_RESTRICTED_HTTP = frozenset({401, 402, 403, 407, 429, 451})
_EXECUTABLE_SUFFIXES = frozenset(
    {
        ".exe", ".dll", ".so", ".dylib", ".bat", ".cmd", ".sh", ".ps1", ".vbs",
        ".js", ".mjs", ".cjs", ".py", ".rb", ".pl", ".jar", ".msi", ".zip",
        ".tar", ".gz", ".7z", ".rar", ".bin", ".iso", ".apk",
    }
)
_ALLOWED_TEXT_TYPES = ("text/html", "text/plain", "application/xhtml+xml", "text/markdown", "application/json", "text/csv")


@dataclass
class SourceQuality:
    """Explainable quality verdict for one candidate public source."""

    score: float
    grade: str  # "high" | "medium" | "low" | "rejected"
    accepted: bool
    reasons: List[str] = field(default_factory=list)
    rejected_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _domain_matches(domain: str, patterns: List[str]) -> bool:
    dom = domain.lower().lstrip(".")
    for pat in patterns:
        p = pat.lower().strip().lstrip(".")
        if dom == p or dom.endswith("." + p):
            return True
    return False


def evaluate_source(
    url: str,
    title: str = "",
    snippet: str = "",
    domain: str = "",
    verification_status: str = "unverified",
    provider: str = "",
    publication_date: Optional[str] = None,
    http_status: Optional[int] = None,
    content_type: str = "",
    notes: str = "",
    body_text: str = "",
    trusted_domains: Optional[List[str]] = None,
    domain_filter: Optional[DomainFilter] = None,
    min_quality_score: float = 0.50,
) -> SourceQuality:
    """Evaluate a discovered source without trusting or executing any downloaded content."""
    check = validate_url(url)
    if not check.valid:
        return SourceQuality(0.0, "rejected", False, ["invalid_public_url"], check.reason)
    canonical = check.canonical_url
    dom = domain or check.domain

    if domain_filter is not None:
        allowed, reason = domain_filter.is_allowed(dom)
        if not allowed:
            return SourceQuality(0.0, "rejected", False, ["domain_filtered"], reason)

    path = urlsplit(canonical).path.lower()
    if any(path.endswith(suffix) for suffix in _EXECUTABLE_SUFFIXES):
        return SourceQuality(
            0.0, "rejected", False, ["executable_or_archive_declined"],
            "Downloaded code/archives are never executed or stored as learning documents.",
        )

    if verification_status in _BLOCKED_VERIFICATION:
        return SourceQuality(
            0.0, "rejected", False, [verification_status],
            f"Website restriction or safety policy respected ({verification_status}); not bypassed.",
        )
    if http_status in _RESTRICTED_HTTP:
        return SourceQuality(
            0.0, "rejected", False, ["http_access_restricted"],
            f"HTTP {http_status} access restriction respected; not bypassed.",
        )
    if content_type and not any(t in content_type.lower() for t in _ALLOWED_TEXT_TYPES):
        return SourceQuality(
            0.0, "rejected", False, ["non_text_content"],
            f"Non-text content type '{content_type[:60]}' declined (no code execution).",
        )
    lowered_notes = (notes or "").lower()
    if "paywall" in lowered_notes or "captcha" in lowered_notes:
        return SourceQuality(
            0.0, "rejected", False, ["paywall_or_captcha_respected"],
            "Paywall/CAPTCHA restriction respected; not bypassed.",
        )

    score = 0.0
    reasons: List[str] = []
    if canonical.startswith("https://"):
        score += 0.15
        reasons.append("https")
    if verification_status == "verified":
        score += 0.25
        reasons.append("verified_fetch")
    else:
        score += 0.05
        reasons.append("unverified_metadata")
    if trusted_domains and _domain_matches(dom, trusted_domains):
        score += 0.20
        reasons.append("trusted_domain")
    if str(title or "").strip():
        score += 0.10
        reasons.append("has_title")
    text_len = len(body_text or snippet or "")
    if text_len >= 600:
        score += 0.15
        reasons.append("substantive_content")
    elif text_len >= 160:
        score += 0.08
        reasons.append("adequate_snippet")
    else:
        reasons.append("thin_content")
    if publication_date:
        score += 0.10
        reasons.append("dated_source")
    if provider in ("wikipedia", "duckduckgo_instant", "searxng", "custom_json"):
        score += 0.05
        reasons.append("official_api_provider")
    if "noindex" in lowered_notes or "noarchive" in lowered_notes:
        score -= 0.20
        reasons.append("robots_meta_notice")

    score = round(max(0.0, min(1.0, score)), 4)
    if score < min_quality_score:
        return SourceQuality(
            score, "rejected", False, reasons,
            f"Quality score {score:.2f} below required {min_quality_score:.2f}.",
        )
    grade = "high" if score >= 0.75 else ("medium" if score >= 0.50 else "low")
    return SourceQuality(score, grade, True, reasons)
