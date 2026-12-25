"""
DARCK NEURAL CORE — Deep Reader Data Models & Configuration (Phase 04)
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

SUPPORTED_FORMATS = ("html", "txt", "md", "pdf", "docx", "json", "csv")

EXTENSION_TO_FORMAT = {
    ".html": "html",
    ".htm": "html",
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
    ".pdf": "pdf",
    ".docx": "docx",
    ".json": "json",
    ".csv": "csv",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ExtractedSection:
    """Chunk of extracted text preserving page/section/row provenance."""

    index: int
    text: str
    page_number: Optional[int] = None
    section_label: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AttributedFact:
    """Important declarative statement linked to its exact document source and page/section."""

    statement: str
    source_ref: str
    page_number: Optional[int] = None
    section_label: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AnalyzedDocument:
    """Complete structured output stored in the Knowledge Vault index."""

    title: str
    original_filename: str
    file_format: str
    source_url: Optional[str]
    source_ref: str
    content_hash: str
    classification: str
    language: str
    language_confidence: float
    summary: str
    summary_provider: str
    keywords: List[str]
    topics: List[str]
    facts: List[AttributedFact]
    char_count: int
    word_count: int
    page_count: Optional[int]
    file_size_bytes: int
    created_at: str = field(default_factory=utc_now_iso)
    excerpt: str = ""
    doc_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["facts"] = [f.to_dict() if isinstance(f, AttributedFact) else f for f in self.facts]
        return data


@dataclass
class ProcessingHistoryEntry:
    """Audit entry for each Deep Reader processing run."""

    filename: str
    file_format: str
    status: str  # "completed" | "duplicate" | "rejected" | "failed"
    source_url: Optional[str]
    file_size_bytes: int
    duration_ms: float
    doc_id: Optional[int]
    summary_provider: Optional[str]
    message: str
    processed_at: str = field(default_factory=utc_now_iso)
    history_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ReaderConfig:
    """Lightweight configuration tuned for 4 GB RAM machines."""

    max_file_bytes: int = 5 * 1024 * 1024  # 5 MB upload/read limit
    max_extracted_chars: int = 120_000     # ~120 KB text cap per doc
    max_pdf_pages: int = 80                # Bounds memory on huge PDFs
    max_docx_uncompressed_bytes: int = 15 * 1024 * 1024
    max_docx_entries: int = 200
    max_csv_rows: int = 1500
    ai_provider: str = "auto"              # "auto" | "gemini" | "openai_compatible" | "extractive"
    ai_model: str = ""
    ai_timeout_s: float = 20.0
    max_summary_input_chars: int = 8000
    base_dir: str = field(default_factory=lambda: str(Path(__file__).resolve().parent.parent))
    vault_db_path: str = "data/knowledge_vault.db"
    config_file: str = "config/deep_reader.json"

    def resolved_vault_db_path(self) -> Path:
        p = Path(self.vault_db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.max_file_bytes < 1024 or self.max_file_bytes > 25 * 1024 * 1024:
            raise ValueError("max_file_bytes must be between 1 KB and 25 MB.")
        if self.max_extracted_chars < 500:
            raise ValueError("max_extracted_chars must be >= 500.")
        if self.max_pdf_pages < 1:
            raise ValueError("max_pdf_pages must be >= 1.")
        if self.ai_provider not in ("auto", "gemini", "openai_compatible", "extractive"):
            raise ValueError(f"Invalid ai_provider '{self.ai_provider}'.")

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["resolved_vault_db_path"] = str(self.resolved_vault_db_path())
        return data


def load_reader_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
) -> ReaderConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = ReaderConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()

    if target.exists():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            allowed = set(ReaderConfig.__dataclass_fields__.keys())
            for k, v in payload.items():
                if k in allowed and k != "base_dir":
                    setattr(cfg, k, v)
        cfg.config_file = str(target)

    env_provider = os.environ.get("DNC_AI_PROVIDER", "").strip().lower()
    if env_provider in ("auto", "gemini", "openai_compatible", "extractive"):
        cfg.ai_provider = env_provider
    env_model = os.environ.get("DNC_AI_MODEL", "").strip()
    if env_model:
        cfg.ai_model = env_model

    cfg.validate()
    return cfg
