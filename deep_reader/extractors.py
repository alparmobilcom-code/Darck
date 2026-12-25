"""
DARCK NEURAL CORE — Multi-Format Document Text Extractors (Phase 04)
Supports HTML, TXT, Markdown, PDF (page-numbered via pypdf), DOCX (stdlib XML), JSON, and CSV.
All input is treated strictly as untrusted data; nothing is executed.
"""

from __future__ import annotations

import csv
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import List, Optional

from .models import ExtractedSection, ReaderConfig

_IGNORED_HTML_TAGS = frozenset({"script", "style", "noscript", "iframe", "object", "embed", "svg"})
_BLOCK_HTML_TAGS = frozenset({"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"})


@dataclass
class ExtractionOutput:
    title: str
    sections: List[ExtractedSection]
    full_text: str
    page_count: Optional[int] = None
    truncated: bool = False


class _SafeHTMLTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._ignore_depth = 0
        self._in_title = False
        self._title_parts: List[str] = []
        self._text_parts: List[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in _IGNORED_HTML_TAGS:
            self._ignore_depth += 1
            return
        if t == "title" and self._ignore_depth == 0:
            self._in_title = True
            return
        if t in _BLOCK_HTML_TAGS and self._ignore_depth == 0:
            self._text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _IGNORED_HTML_TAGS and self._ignore_depth > 0:
            self._ignore_depth -= 1
            return
        if t == "title":
            self._in_title = False
            return
        if t in _BLOCK_HTML_TAGS and self._ignore_depth == 0:
            self._text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._ignore_depth > 0:
            return
        if self._in_title:
            self._title_parts.append(data)
        else:
            self._text_parts.append(data)

    def get_title(self) -> str:
        raw = " ".join(self._title_parts)
        cleaned = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", raw, flags=re.IGNORECASE | re.DOTALL)
        cleaned = re.sub(r"<[^>]+>", "", cleaned)
        return re.sub(r"\s+", " ", cleaned).strip()[:200]

    def get_text(self) -> str:
        joined = "".join(self._text_parts)
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in joined.splitlines()]
        return "\n".join(ln for ln in lines if ln)


def _decode_text(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _truncate_sections(sections: List[ExtractedSection], max_chars: int) -> tuple[List[ExtractedSection], str, bool]:
    kept: List[ExtractedSection] = []
    parts: List[str] = []
    total = 0
    truncated = False

    for sec in sections:
        text = sec.text.strip()
        if not text:
            continue
        remaining = max_chars - total
        if remaining <= 0:
            truncated = True
            break
        if len(text) > remaining:
            text = text[:remaining]
            truncated = True
        kept.append(ExtractedSection(
            index=len(kept),
            text=text,
            page_number=sec.page_number,
            section_label=sec.section_label,
        ))
        parts.append(text)
        total += len(text) + 1
        if truncated:
            break

    return kept, "\n\n".join(parts), truncated


def _extract_html(raw: bytes, fallback_title: str, config: ReaderConfig) -> ExtractionOutput:
    parser = _SafeHTMLTextParser()
    parser.feed(_decode_text(raw))
    parser.close()
    title = parser.get_title() or fallback_title
    text = parser.get_text()
    sections, full, trunc = _truncate_sections(
        [ExtractedSection(index=0, text=text, page_number=1, section_label="body")],
        config.max_extracted_chars,
    )
    return ExtractionOutput(title=title, sections=sections, full_text=full, page_count=1, truncated=trunc)


def _extract_txt(raw: bytes, fallback_title: str, config: ReaderConfig) -> ExtractionOutput:
    text = _decode_text(raw).replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    if not paragraphs:
        paragraphs = [text.strip()] if text.strip() else []
    secs = [ExtractedSection(index=i, text=p, section_label=f"para-{i+1}") for i, p in enumerate(paragraphs)]
    sections, full, trunc = _truncate_sections(secs, config.max_extracted_chars)
    return ExtractionOutput(title=fallback_title, sections=sections, full_text=full, page_count=None, truncated=trunc)


def _extract_markdown(raw: bytes, fallback_title: str, config: ReaderConfig) -> ExtractionOutput:
    text = _decode_text(raw).replace("\r\n", "\n").replace("\r", "\n")
    title = fallback_title
    sections_raw: List[ExtractedSection] = []
    current_label = "intro"
    current_lines: List[str] = []

    for line in text.splitlines():
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            if current_lines:
                sections_raw.append(
                    ExtractedSection(index=len(sections_raw), text="\n".join(current_lines), section_label=current_label)
                )
                current_lines = []
            heading = m.group(2).strip()
            if len(m.group(1)) == 1 and title == fallback_title and heading:
                title = heading[:200]
            current_label = heading[:80] or "section"
            current_lines.append(heading)
        else:
            # Strip basic markdown syntax characters without losing readable prose
            cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
            cleaned = cleaned.replace("```", "").strip()
            if cleaned:
                current_lines.append(cleaned)

    if current_lines:
        sections_raw.append(
            ExtractedSection(index=len(sections_raw), text="\n".join(current_lines), section_label=current_label)
        )

    sections, full, trunc = _truncate_sections(sections_raw, config.max_extracted_chars)
    return ExtractionOutput(title=title, sections=sections, full_text=full, page_count=None, truncated=trunc)


def _extract_pdf(raw: bytes, fallback_title: str, config: ReaderConfig) -> ExtractionOutput:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    total_pages = len(reader.pages)
    title = fallback_title
    if reader.metadata and getattr(reader.metadata, "title", None):
        meta_title = str(reader.metadata.title).strip()
        if meta_title:
            title = meta_title[:200]

    secs: List[ExtractedSection] = []
    pages_to_read = min(total_pages, config.max_pdf_pages)
    for page_idx in range(pages_to_read):
        page_text = (reader.pages[page_idx].extract_text() or "").strip()
        if page_text:
            secs.append(
                ExtractedSection(
                    index=len(secs),
                    text=page_text,
                    page_number=page_idx + 1,
                    section_label=f"page-{page_idx + 1}",
                )
            )
    sections, full, trunc = _truncate_sections(secs, config.max_extracted_chars)
    if total_pages > config.max_pdf_pages:
        trunc = True
    return ExtractionOutput(title=title, sections=sections, full_text=full, page_count=total_pages, truncated=trunc)


def _extract_docx(raw: bytes, fallback_title: str, config: ReaderConfig) -> ExtractionOutput:
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        xml_bytes = zf.read("word/document.xml")

    # Defend against entity expansion by rejecting <!DOCTYPE / <!ENTITY declarations
    head_check = xml_bytes[:4096].lower()
    if b"<!entity" in head_check or b"<!doctype" in head_check:
        raise ValueError("Unsafe XML DTD/ENTITY declaration rejected in DOCX.")

    root = ET.fromstring(xml_bytes)
    paragraphs: List[ExtractedSection] = []
    for p_el in root.iter(f"{{{ns['w']}}}p"):
        texts = [t.text for t in p_el.iter(f"{{{ns['w']}}}t") if t.text]
        line = "".join(texts).strip()
        if line:
            paragraphs.append(
                ExtractedSection(
                    index=len(paragraphs),
                    text=line,
                    section_label=f"para-{len(paragraphs) + 1}",
                )
            )

    title = paragraphs[0].text[:120] if paragraphs and len(paragraphs[0].text) <= 120 else fallback_title
    sections, full, trunc = _truncate_sections(paragraphs, config.max_extracted_chars)
    return ExtractionOutput(title=title, sections=sections, full_text=full, page_count=None, truncated=trunc)


def _flatten_json(node: object, prefix: str = "", out: Optional[List[str]] = None, depth: int = 0) -> List[str]:
    if out is None:
        out = []
    if depth > 6 or len(out) >= 400:
        return out
    if isinstance(node, dict):
        for k, v in node.items():
            key = f"{prefix}.{k}" if prefix else str(k)
            _flatten_json(v, key, out, depth + 1)
    elif isinstance(node, list):
        for idx, item in enumerate(node[:100]):
            key = f"{prefix}[{idx}]" if prefix else f"[{idx}]"
            _flatten_json(item, key, out, depth + 1)
    elif node is not None:
        val = str(node).strip()
        if val:
            out.append(f"{prefix}: {val}" if prefix else val)
    return out


def _extract_json(raw: bytes, fallback_title: str, config: ReaderConfig) -> ExtractionOutput:
    parsed = json.loads(_decode_text(raw))
    title = fallback_title
    if isinstance(parsed, dict):
        for candidate in ("title", "name", "heading"):
            if isinstance(parsed.get(candidate), str) and parsed[candidate].strip():
                title = parsed[candidate].strip()[:200]
                break
    lines = _flatten_json(parsed)
    secs = [ExtractedSection(index=0, text="\n".join(lines), section_label="json-root")]
    sections, full, trunc = _truncate_sections(secs, config.max_extracted_chars)
    return ExtractionOutput(title=title, sections=sections, full_text=full, page_count=None, truncated=trunc)


def _extract_csv(raw: bytes, fallback_title: str, config: ReaderConfig) -> ExtractionOutput:
    text = _decode_text(raw)
    reader = csv.reader(io.StringIO(text))
    rows = []
    for idx, row in enumerate(reader):
        if idx >= config.max_csv_rows:
            break
        cleaned = [cell.strip() for cell in row]
        if any(cleaned):
            rows.append(cleaned)

    if not rows:
        return ExtractionOutput(title=fallback_title, sections=[], full_text="", page_count=None)

    headers = rows[0]
    lines: List[str] = [f"Columns ({len(headers)}): {', '.join(headers)}"]
    for row_idx, r in enumerate(rows[1:], start=1):
        pairs = [
            f"{headers[c] if c < len(headers) and headers[c] else f'col{c+1}'}={val}"
            for c, val in enumerate(r)
            if val
        ]
        if pairs:
            lines.append(f"Row {row_idx}: " + "; ".join(pairs))

    secs = [
        ExtractedSection(
            index=0,
            text="\n".join(lines),
            section_label=f"rows-1-{max(1, len(rows) - 1)}",
        )
    ]
    sections, full, trunc = _truncate_sections(secs, config.max_extracted_chars)
    if len(rows) >= config.max_csv_rows:
        trunc = True
    return ExtractionOutput(title=fallback_title, sections=sections, full_text=full, page_count=None, truncated=trunc)


def extract_document(
    raw: bytes,
    file_format: str,
    filename: str,
    config: ReaderConfig,
) -> ExtractionOutput:
    """Dispatch extraction safely for any supported format."""
    fallback_title = filename.rsplit(".", 1)[0].replace("_", " ").strip() or filename
    fmt = file_format.lower()
    if fmt == "html":
        return _extract_html(raw, fallback_title, config)
    if fmt == "txt":
        return _extract_txt(raw, fallback_title, config)
    if fmt == "md":
        return _extract_markdown(raw, fallback_title, config)
    if fmt == "pdf":
        return _extract_pdf(raw, fallback_title, config)
    if fmt == "docx":
        return _extract_docx(raw, fallback_title, config)
    if fmt == "json":
        return _extract_json(raw, fallback_title, config)
    if fmt == "csv":
        return _extract_csv(raw, fallback_title, config)
    raise ValueError(f"Unsupported format: '{file_format}'.")
