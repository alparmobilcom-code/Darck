"""
DARCK NEURAL CORE — Safe HTML Metadata Extractor (Phase 03)
Treats ALL downloaded content strictly as untrusted data.
Never executes scripts, styles, or embedded content; extracts plain-text metadata only.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Optional

_IGNORED_TAGS = frozenset({"script", "style", "noscript", "iframe", "object", "embed", "svg"})
_PAYWALL_HINTS = (
    "subscribe to read",
    "subscription required",
    "sign in to continue reading",
    "members only",
    "paywall",
)
_PUB_META_KEYS = frozenset(
    {
        "article:published_time",
        "og:article:published_time",
        "date",
        "pubdate",
        "publishdate",
        "publish-date",
        "dc.date",
        "dc.date.issued",
        "dcterms.date",
        "parsely-pub-date",
    }
)


@dataclass(frozen=True)
class ExtractedMetadata:
    title: str = ""
    publication_date: Optional[str] = None
    paywall_detected: bool = False
    noindex_or_noarchive: bool = False


class _SafeMetaParser(HTMLParser):
    """Minimal stdlib parser that collects <title>, <meta>, and JSON-LD datePublished safely."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_title = False
        self._in_ld_json = False
        self._ignore_depth = 0
        self._title_parts: list[str] = []
        self._ld_parts: list[str] = []
        self.publication_date: Optional[str] = None
        self.noindex_or_noarchive = False
        self.paywall_detected = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "").strip() for k, v in attrs}

        if t == "script" and "ld+json" in attr_map.get("type", "").lower():
            self._in_ld_json = True
            self._ld_parts = []
            return

        if t in _IGNORED_TAGS:
            self._ignore_depth += 1
            return

        if t == "title" and self._ignore_depth == 0:
            self._in_title = True
            return

        if t == "meta":
            name = (attr_map.get("name") or attr_map.get("property") or "").lower()
            content = attr_map.get("content", "")
            if not content:
                return
            if name in _PUB_META_KEYS and not self.publication_date:
                self.publication_date = _clean_date_str(content)
            elif name == "robots":
                low = content.lower()
                if "noindex" in low or "noarchive" in low:
                    self.noindex_or_noarchive = True
            elif name == "isaccessibleforfree" and content.lower() == "false":
                self.paywall_detected = True

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "script" and self._in_ld_json:
            self._in_ld_json = False
            self._parse_ld_json("".join(self._ld_parts))
            self._ld_parts = []
            return
        if t in _IGNORED_TAGS and self._ignore_depth > 0:
            self._ignore_depth -= 1
            return
        if t == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_ld_json:
            # Cap JSON-LD buffer to prevent memory abuse from untrusted pages
            if sum(len(x) for x in self._ld_parts) < 32768:
                self._ld_parts.append(data)
            return
        if self._ignore_depth > 0:
            return
        if self._in_title and len(self._title_parts) < 8:
            self._title_parts.append(data)

    def _parse_ld_json(self, raw_json: str) -> None:
        if self.publication_date and self.paywall_detected:
            return
        try:
            obj = json.loads(raw_json)
        except Exception:
            return
        self._walk_ld(obj, depth=0)

    def _walk_ld(self, node: object, depth: int) -> None:
        if depth > 4:
            return
        if isinstance(node, dict):
            if not self.publication_date:
                dp = node.get("datePublished") or node.get("dateCreated")
                if isinstance(dp, str) and dp.strip():
                    self.publication_date = _clean_date_str(dp)
            if node.get("isAccessibleForFree") is False:
                self.paywall_detected = True
            for val in node.values():
                if isinstance(val, (dict, list)):
                    self._walk_ld(val, depth + 1)
        elif isinstance(node, list):
            for item in node[:12]:
                self._walk_ld(item, depth + 1)

    def get_title(self) -> str:
        raw = " ".join(self._title_parts)
        # HTML5 treats <title> as RCDATA; strip any embedded script/style or tag text defensively
        cleaned = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", raw, flags=re.IGNORECASE | re.DOTALL)
        cleaned = re.sub(r"<[^>]+>", "", cleaned)
        return re.sub(r"\s+", " ", cleaned).strip()[:240]


def _clean_date_str(value: str) -> Optional[str]:
    text = value.strip()
    if not text:
        return None
    # Keep normalized ISO-like prefix when present
    m = re.match(r"^(\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?)", text)
    if m:
        return m.group(1)
    return text[:40]


def extract_metadata(html_text: str) -> ExtractedMetadata:
    """Safely extract title, publication date, and access/paywall hints from untrusted HTML."""
    if not html_text:
        return ExtractedMetadata()
    parser = _SafeMetaParser()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception:
        # Malformed HTML must never crash discovery
        pass

    paywall = parser.paywall_detected
    if not paywall:
        sample = html_text[:6000].lower()
        # Only flag obvious paywall text if not inside giant markup blobs
        for hint in _PAYWALL_HINTS:
            if hint in sample:
                paywall = True
                break

    return ExtractedMetadata(
        title=parser.get_title(),
        publication_date=parser.publication_date,
        paywall_detected=paywall,
        noindex_or_noarchive=parser.noindex_or_noarchive,
    )
