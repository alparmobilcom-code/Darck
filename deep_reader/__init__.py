"""DARCK NEURAL CORE — Deep Reader Package (Phase 04)."""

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
    AttributedFact,
    ExtractedSection,
    ProcessingHistoryEntry,
    ReaderConfig,
    load_reader_config,
)
from .module import DeepReaderModule
from .service import DeepReaderService
from .summarizer import (
    ExtractiveFallbackSummarizer,
    GeminiSummarizer,
    OpenAICompatibleSummarizer,
    SummarizerProvider,
    SummaryResult,
    create_summarizer,
)
from .validation import ValidationError, sanitize_filename, validate_document_input
from .vault_store import KnowledgeVaultStore

__all__ = [
    "AnalyzedDocument",
    "AttributedFact",
    "DeepReaderModule",
    "DeepReaderService",
    "ExtractedSection",
    "ExtractiveFallbackSummarizer",
    "GeminiSummarizer",
    "KnowledgeVaultStore",
    "OpenAICompatibleSummarizer",
    "ProcessingHistoryEntry",
    "ReaderConfig",
    "SUPPORTED_FORMATS",
    "SummarizerProvider",
    "SummaryResult",
    "ValidationError",
    "classify_document",
    "compute_content_hash",
    "create_summarizer",
    "detect_language",
    "extract_document",
    "extract_facts",
    "extract_keywords",
    "identify_topics",
    "load_reader_config",
    "sanitize_filename",
    "validate_document_input",
]
