"""Temporal activity wrappers for the Deep Reader analysis pipeline.

Each wrapper imports the real project function inside its body so tests need no
application dependencies. Activity inputs and results are plain dicts.
"""

from __future__ import annotations

import base64
from typing import Any, Dict

from temporalio import activity


def _document_bytes(request: Dict[str, Any]) -> bytes:
    return base64.b64decode(request["content_b64"])


@activity.defn
def validate_document_input(request: Dict[str, Any]) -> Dict[str, Any]:
    from deep_reader.models import load_reader_config
    from deep_reader.validation import validate_document_input as _validate_document_input

    config = load_reader_config()
    data = _document_bytes(request)
    explicit_format = request.get("format") or None
    safe_name, fmt = _validate_document_input(
        request["filename"], data, config, explicit_format=explicit_format
    )
    return {"filename": safe_name, "format": fmt}


@activity.defn
def extract_document(request: Dict[str, Any]) -> Dict[str, Any]:
    from deep_reader.extractors import extract_document as _extract_document
    from deep_reader.models import load_reader_config

    config = load_reader_config()
    data = _document_bytes(request)
    extracted = _extract_document(data, request["format"], request["filename"], config)
    return {
        "title": extracted.title,
        "full_text": extracted.full_text,
        "sections": [section.to_dict() for section in extracted.sections],
        "page_count": extracted.page_count,
        "truncated": extracted.truncated,
    }


@activity.defn
def compute_content_hash(text: str) -> Dict[str, Any]:
    from deep_reader.analyzer import compute_content_hash as _compute_content_hash

    return {"content_hash": _compute_content_hash(text)}


@activity.defn
def detect_language(text: str) -> Dict[str, Any]:
    from deep_reader.analyzer import detect_language as _detect_language

    language, confidence = _detect_language(text)
    return {"language": language, "confidence": confidence}


@activity.defn
def classify_document(request: Dict[str, Any]) -> Dict[str, Any]:
    from deep_reader.analyzer import classify_document as _classify_document

    classification = _classify_document(
        request["format"], request["text"], request.get("title", "")
    )
    return {"classification": classification}


@activity.defn
def extract_keywords(request: Dict[str, Any]) -> Dict[str, Any]:
    from deep_reader.analyzer import extract_keywords as _extract_keywords

    keywords = _extract_keywords(
        request["text"],
        language=request.get("language", "en"),
        top_k=int(request.get("top_k", 12)),
    )
    return {"keywords": list(keywords)}


@activity.defn
def identify_topics(request: Dict[str, Any]) -> Dict[str, Any]:
    from deep_reader.analyzer import identify_topics as _identify_topics

    topics = _identify_topics(
        request["text"],
        list(request.get("keywords", [])),
        max_topics=int(request.get("max_topics", 4)),
    )
    return {"topics": list(topics)}


@activity.defn
def extract_facts(request: Dict[str, Any]) -> Dict[str, Any]:
    from deep_reader.analyzer import extract_facts as _extract_facts
    from deep_reader.models import ExtractedSection

    sections = [
        ExtractedSection(
            index=int(item.get("index", idx)),
            text=item["text"],
            page_number=item.get("page_number"),
            section_label=item.get("section_label"),
        )
        for idx, item in enumerate(request.get("sections", []))
    ]
    facts = _extract_facts(
        sections,
        source_ref=request["source_ref"],
        max_facts=int(request.get("max_facts", 8)),
    )
    return {"facts": [fact.to_dict() for fact in facts]}


@activity.defn
def summarize_document(request: Dict[str, Any]) -> Dict[str, Any]:
    from deep_reader.models import load_reader_config
    from deep_reader.summarizer import create_summarizer

    config = load_reader_config()
    summarizer = create_summarizer(config)
    result = summarizer.summarize(
        request.get("title", ""),
        request["text"],
        max_chars=int(request.get("max_chars", config.max_summary_input_chars)),
    )
    return {
        "text": result.text,
        "provider": result.provider,
        "is_ai_generated": result.is_ai_generated,
    }


ACTIVITIES = [
    validate_document_input,
    extract_document,
    compute_content_hash,
    detect_language,
    classify_document,
    extract_keywords,
    identify_topics,
    extract_facts,
    summarize_document,
]
