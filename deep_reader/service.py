"""
DARCK NEURAL CORE — Deep Reader Processing Service (Phase 04)
Coordinates safe validation, 7-format extraction, analysis, duplicate detection,
AI/fallback summarization, Knowledge Vault indexing, progress tracking, and events.
"""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from core.event_bus import EventBus
from core.logging_system import StructuredLogger

from .analyzer import (
    classify_document,
    compute_content_hash,
    detect_language,
    extract_facts,
    extract_keywords,
    identify_topics,
)
from .extractors import extract_document
from .models import (
    SUPPORTED_FORMATS,
    AnalyzedDocument,
    ProcessingHistoryEntry,
    ReaderConfig,
)
from .summarizer import ExtractiveFallbackSummarizer, SummarizerProvider, create_summarizer
from .validation import ValidationError, sanitize_filename, validate_document_input
from .vault_store import KnowledgeVaultStore


class DeepReaderService:
    """Modular document and webpage analysis engine linked to Knowledge Vault."""

    def __init__(
        self,
        config: ReaderConfig,
        vault: Optional[KnowledgeVaultStore] = None,
        summarizer: Optional[SummarizerProvider] = None,
        event_bus: Optional[EventBus] = None,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.config = config
        self.config.validate()
        self.vault = vault if vault is not None else KnowledgeVaultStore(config.resolved_vault_db_path())
        self._owns_vault = vault is None
        self.summarizer: SummarizerProvider = summarizer if summarizer is not None else create_summarizer(config)
        self.event_bus = event_bus
        self.logger = logger
        self._jobs: Dict[str, Dict[str, Any]] = {}

    def _log(self, level: str, message: str, error: Optional[BaseException] = None, **ctx: Any) -> None:
        if self.logger is not None:
            self.logger.log(level, "deep_reader", message, context=ctx, error=error)

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        if self.event_bus is not None:
            self.event_bus.publish(topic, payload, source="deep_reader")

    def _set_job(self, job_id: str, stage: str, progress: int, filename: str, status: str = "running", message: str = "") -> None:
        with self._lock:
            self._jobs[job_id] = {
                "job_id": job_id,
                "filename": filename,
                "stage": stage,
                "progress": progress,
                "status": status,
                "message": message,
            }
            # Bound job progress cache for low RAM
            if len(self._jobs) > 25:
                oldest = next(iter(self._jobs))
                self._jobs.pop(oldest, None)

    def analyze_bytes(
        self,
        filename: str,
        data: bytes,
        source_url: Optional[str] = None,
        explicit_format: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Validate, extract, analyze, summarize, and index a document into Knowledge Vault."""
        started = time.perf_counter()
        job_id = uuid.uuid4().hex[:10]
        raw_name = sanitize_filename(filename)
        self._set_job(job_id, "validating", 10, raw_name)

        try:
            safe_name, fmt = validate_document_input(
                filename=filename,
                data=data,
                config=self.config,
                explicit_format=explicit_format,
            )
        except ValidationError as exc:
            dur = round((time.perf_counter() - started) * 1000.0, 2)
            self._set_job(job_id, "rejected", 100, raw_name, status="rejected", message=str(exc))
            hist = self.vault.add_history(
                ProcessingHistoryEntry(
                    filename=raw_name,
                    file_format=(explicit_format or "unknown").lower(),
                    status="rejected",
                    source_url=source_url,
                    file_size_bytes=len(data) if isinstance(data, (bytes, bytearray)) else 0,
                    duration_ms=dur,
                    doc_id=None,
                    summary_provider=None,
                    message=str(exc),
                )
            )
            self._log("WARNING", f"Rejected unsafe/invalid document '{raw_name}': {exc}")
            return {"ok": False, "status": "rejected", "error": str(exc), "job_id": job_id, "history": hist.to_dict()}

        self._set_job(job_id, "extracting", 30, safe_name)
        try:
            extracted = extract_document(data, fmt, safe_name, self.config)
        except Exception as exc:
            dur = round((time.perf_counter() - started) * 1000.0, 2)
            err_msg = f"Extraction failed ({type(exc).__name__}): {exc}"
            self._set_job(job_id, "failed", 100, safe_name, status="failed", message=err_msg)
            hist = self.vault.add_history(
                ProcessingHistoryEntry(
                    filename=safe_name,
                    file_format=fmt,
                    status="failed",
                    source_url=source_url,
                    file_size_bytes=len(data),
                    duration_ms=dur,
                    doc_id=None,
                    summary_provider=None,
                    message=err_msg,
                )
            )
            self._log("ERROR", f"Extraction error for '{safe_name}'", error=exc)
            return {"ok": False, "status": "failed", "error": err_msg, "job_id": job_id, "history": hist.to_dict()}

        if not extracted.full_text.strip():
            dur = round((time.perf_counter() - started) * 1000.0, 2)
            msg = "No readable text found in document."
            self._set_job(job_id, "rejected", 100, safe_name, status="rejected", message=msg)
            hist = self.vault.add_history(
                ProcessingHistoryEntry(
                    filename=safe_name,
                    file_format=fmt,
                    status="rejected",
                    source_url=source_url,
                    file_size_bytes=len(data),
                    duration_ms=dur,
                    doc_id=None,
                    summary_provider=None,
                    message=msg,
                )
            )
            return {"ok": False, "status": "rejected", "error": msg, "job_id": job_id, "history": hist.to_dict()}

        # Duplicate content detection via normalized SHA-256 hash
        content_hash = compute_content_hash(extracted.full_text)
        existing = self.vault.find_by_hash(content_hash)
        if existing is not None:
            dur = round((time.perf_counter() - started) * 1000.0, 2)
            msg = f"Duplicate content matches existing document #{existing.doc_id} ('{existing.title}')."
            self._set_job(job_id, "duplicate", 100, safe_name, status="duplicate", message=msg)
            hist = self.vault.add_history(
                ProcessingHistoryEntry(
                    filename=safe_name,
                    file_format=fmt,
                    status="duplicate",
                    source_url=source_url,
                    file_size_bytes=len(data),
                    duration_ms=dur,
                    doc_id=existing.doc_id,
                    summary_provider=existing.summary_provider,
                    message=msg,
                )
            )
            return {
                "ok": True,
                "status": "duplicate",
                "duplicate": True,
                "document": existing.to_dict(),
                "job_id": job_id,
                "history": hist.to_dict(),
            }

        self._set_job(job_id, "analyzing", 55, safe_name)
        lang, lang_conf = detect_language(extracted.full_text)
        doc_class = classify_document(fmt, extracted.full_text, extracted.title)
        keywords = extract_keywords(extracted.full_text, language=lang, top_k=12)
        topics = identify_topics(extracted.full_text, keywords, max_topics=4)
        source_ref = source_url.strip() if source_url and source_url.strip() else f"file:{safe_name}"
        facts = extract_facts(extracted.sections, source_ref=source_ref, max_facts=8)

        # Summarization (real AI provider if configured, else honest extractive fallback)
        self._set_job(job_id, "summarizing", 78, safe_name)
        try:
            sum_res = self.summarizer.summarize(
                extracted.title,
                extracted.full_text,
                max_chars=self.config.max_summary_input_chars,
            )
        except Exception as exc:
            self._log("WARNING", f"AI summarizer '{self.summarizer.name}' failed; using extractive fallback", error=exc)
            sum_res = ExtractiveFallbackSummarizer().summarize(
                extracted.title,
                extracted.full_text,
                max_chars=self.config.max_summary_input_chars,
            )

        self._set_job(job_id, "indexing", 92, safe_name)
        word_count = len(extracted.full_text.split())
        doc = AnalyzedDocument(
            title=extracted.title,
            original_filename=safe_name,
            file_format=fmt,
            source_url=source_url.strip() if source_url and source_url.strip() else None,
            source_ref=source_ref,
            content_hash=content_hash,
            classification=doc_class,
            language=lang,
            language_confidence=lang_conf,
            summary=sum_res.text,
            summary_provider=sum_res.provider,
            keywords=keywords,
            topics=topics,
            facts=facts,
            char_count=len(extracted.full_text),
            word_count=word_count,
            page_count=extracted.page_count,
            file_size_bytes=len(data),
            excerpt=extracted.full_text[:600],
        )

        inserted, stored_doc = self.vault.save_document(doc)
        dur = round((time.perf_counter() - started) * 1000.0, 2)
        status_label = "completed" if inserted else "duplicate"
        msg = (
            f"Indexed into Knowledge Vault (#{stored_doc.doc_id}, {len(stored_doc.facts)} facts, {sum_res.provider})"
            if inserted
            else f"Duplicate content matched #{stored_doc.doc_id}"
        )
        if extracted.truncated:
            msg += " [text truncated to low-RAM cap]"

        self._set_job(job_id, "done", 100, safe_name, status=status_label, message=msg)
        hist = self.vault.add_history(
            ProcessingHistoryEntry(
                filename=safe_name,
                file_format=fmt,
                status=status_label,
                source_url=stored_doc.source_url,
                file_size_bytes=len(data),
                duration_ms=dur,
                doc_id=stored_doc.doc_id,
                summary_provider=stored_doc.summary_provider,
                message=msg,
            )
        )
        self._emit(
            "reader.document_indexed",
            {
                "doc_id": stored_doc.doc_id,
                "filename": safe_name,
                "format": fmt,
                "classification": doc_class,
                "language": lang,
                "facts": len(stored_doc.facts),
                "summary_provider": stored_doc.summary_provider,
                "duplicate": not inserted,
            },
        )
        self._log("INFO", msg, doc_id=stored_doc.doc_id, file_format=fmt, language=lang)
        return {
            "ok": True,
            "status": status_label,
            "duplicate": not inserted,
            "document": stored_doc.to_dict(),
            "job_id": job_id,
            "history": hist.to_dict(),
        }

    def status(self) -> Dict[str, Any]:
        with self._lock:
            jobs = list(reversed(self._jobs.values()))[:10]
        return {
            "supported_formats": list(SUPPORTED_FORMATS),
            "max_file_bytes": self.config.max_file_bytes,
            "max_pdf_pages": self.config.max_pdf_pages,
            "summarizer_provider": self.summarizer.name,
            "ai_available": self.summarizer.name != "extractive_fallback",
            "vault": self.vault.stats(),
            "recent_jobs": jobs,
        }

    def close(self) -> None:
        if self._owns_vault:
            self.vault.close()
