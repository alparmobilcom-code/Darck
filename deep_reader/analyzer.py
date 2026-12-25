"""
DARCK NEURAL CORE — Lightweight Document Analysis Engine (Phase 04)
Deterministic, low-RAM classification, language detection, keyword extraction,
topic identification, source-attributed fact extraction, and content hashing.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from typing import Dict, List, Set, Tuple

from .models import AttributedFact, ExtractedSection

_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿŐőŰű][A-Za-zÀ-ÖØ-öø-ÿŐőŰű0-9_\-]{2,}")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")

_STOPWORDS: Dict[str, Set[str]] = {
    "en": {
        "the", "and", "for", "that", "this", "with", "are", "from", "was", "were", "have",
        "has", "had", "not", "but", "you", "your", "can", "will", "all", "its", "into",
        "more", "than", "also", "been", "being", "their", "there", "which", "when", "what",
        "they", "them", "our", "about", "would", "could", "should", "may", "might", "each",
        "such", "only", "very", "over", "after", "before", "between", "under", "while",
        "where", "both", "through", "during", "using", "used", "use", "one", "two", "row",
        "col", "true", "false", "null", "none",
    },
    "hu": {
        "hogy", "egy", "nem", "van", "volt", "lesz", "mint", "csak", "mert", "vagy",
        "ezt", "azt", "aki", "ami", "már", "még", "fel", "meg", "nagy", "kell", "lehet",
        "szerint", "alapján", "között", "után", "előtt", "ezen", "azon", "és", "a", "az",
        "igen", "nincs", "vannak", "volt", "ezek", "azok",
    },
    "de": {
        "und", "der", "die", "das", "ist", "sind", "mit", "für", "auf", "nicht", "eine",
        "ein", "einer", "von", "den", "dem", "des", "auch", "aus", "bei", "nach", "über",
        "wie", "oder", "aber", "kann", "werden", "wird", "wurde", "sich", "noch",
    },
    "fr": {
        "les", "des", "une", "est", "sont", "pour", "dans", "par", "plus", "sur", "avec",
        "pas", "que", "qui", "mais", "aux", "ces", "cette", "comme", "nous", "vous", "leur",
        "elle", "être", "avoir", "tout", "fait", "aussi", "entre",
    },
    "es": {
        "los", "las", "una", "del", "por", "para", "con", "que", "como", "más", "pero",
        "sus", "sobre", "este", "esta", "son", "fue", "está", "entre", "muy", "sin", "todo",
        "también", "puede", "hacer",
    },
}

_ALL_STOPWORDS = set().union(*_STOPWORDS.values())

_TOPIC_LEXICON: Dict[str, Set[str]] = {
    "software_engineering": {"python", "flask", "api", "code", "module", "function", "server", "framework", "architecture", "test", "testing", "software", "database", "sqlite", "json", "csv", "html", "css", "javascript"},
    "ai_ml": {"neural", "model", "machine", "learning", "intelligence", "embedding", "prompt", "summary", "token", "language", "classification", "inference", "training", "dataset", "llm", "gemini"},
    "cybersecurity": {"security", "auth", "authentication", "encryption", "vulnerability", "firewall", "shield", "policy", "permission", "ssrf", "xss", "privacy", "access", "control", "risk", "audit"},
    "research_science": {"research", "study", "analysis", "experiment", "result", "hypothesis", "method", "paper", "journal", "evidence", "data", "metric", "benchmark", "published"},
    "hardware_performance": {"memory", "ram", "cpu", "disk", "latency", "throughput", "performance", "optimization", "windows", "linux", "thread", "process", "buffer", "cache"},
    "business_finance": {"revenue", "cost", "budget", "market", "growth", "profit", "report", "quarter", "financial", "price", "customer", "product", "strategy"},
}

_FACT_MARKERS = re.compile(
    r"\b(is|are|was|were|contains|supports|requires|uses|provides|measured|reported|released|increased|decreased|must|never|always|van|tartalmaz|támogat)\b",
    re.IGNORECASE,
)


def compute_content_hash(full_text: str) -> str:
    """Compute SHA-256 hash of whitespace-normalized text for duplicate detection."""
    normalized = re.sub(r"\s+", " ", (full_text or "").strip().lower())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def detect_language(text: str) -> Tuple[str, float]:
    """Lightweight stopword-frequency language detector (en, hu, de, fr, es, unknown)."""
    if not text or len(text.strip()) < 20:
        return "unknown", 0.0

    tokens = [t.lower() for t in re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿŐőŰű]+", text[:6000])]
    if len(tokens) < 6:
        return "unknown", 0.0

    scores: Dict[str, int] = {}
    for lang, words in _STOPWORDS.items():
        scores[lang] = sum(1 for tok in tokens if tok in words)

    best_lang = max(scores, key=lambda k: scores[k])
    best_hits = scores[best_lang]
    total_hits = sum(scores.values())
    if best_hits < 2 or total_hits == 0:
        return "unknown", 0.0

    confidence = round(min(0.98, best_hits / max(total_hits, 1)), 2)
    return best_lang, confidence


def classify_document(file_format: str, text: str, title: str = "") -> str:
    """Classify document type from format and content signals."""
    fmt = file_format.lower()
    low = f"{title} {text[:3000]}".lower()

    if fmt == "csv":
        return "data_table"
    if fmt == "json":
        return "structured_json"
    if fmt == "html":
        if any(k in low for k in ("abstract", "doi", "references", "arxiv", "published")):
            return "research_article"
        return "web_page"
    if any(k in low for k in ("abstract", "methodology", "conclusion", "references", "arxiv")):
        return "research_article"
    if any(k in low for k in ("def ", "class ", "import ", "function ", "endpoint", "api", "architecture", "module")):
        return "technical_doc"
    if fmt == "md":
        return "notes"
    if fmt == "pdf":
        return "report_pdf"
    return "general_text"


def extract_keywords(text: str, language: str = "en", top_k: int = 12) -> List[str]:
    """Extract ranked content keywords using simple stopword-filtered term frequency."""
    stops = _ALL_STOPWORDS | _STOPWORDS.get(language, set())
    counts: Counter[str] = Counter()
    for match in _WORD_RE.findall((text or "")[:25000]):
        tok = match.lower().strip("-_")
        if len(tok) < 3 or tok in stops or tok.isdigit():
            continue
        counts[tok] += 1
    return [word for word, _ in counts.most_common(top_k)]


def identify_topics(text: str, keywords: List[str], max_topics: int = 4) -> List[str]:
    """Identify domain topics by matching weighted keyword and text signals."""
    kw_set = set(k.lower() for k in keywords)
    tokens = set(t.lower() for t in _WORD_RE.findall((text or "")[:15000]))
    scored: List[Tuple[int, str]] = []
    for topic, lexicon in _TOPIC_LEXICON.items():
        score = (len(kw_set & lexicon) * 3) + len(tokens & lexicon)
        if score >= 2:
            scored.append((score, topic))
    scored.sort(reverse=True)
    return [name for _, name in scored[:max_topics]] or ["general"]


def extract_facts(
    sections: List[ExtractedSection],
    source_ref: str,
    max_facts: int = 8,
) -> List[AttributedFact]:
    """
    Extract concise factual/metric sentences preserving exact source reference & page/section.
    """
    candidates: List[Tuple[int, AttributedFact]] = []
    seen: Set[str] = set()

    for sec in sections:
        sentences = _SENTENCE_SPLIT_RE.split(sec.text)
        for raw_sent in sentences:
            sent = re.sub(r"\s+", " ", raw_sent).strip()
            if len(sent) < 28 or len(sent) > 260:
                continue
            key = sent.lower()
            if key in seen:
                continue
            score = 0
            if re.search(r"\d", sent):
                score += 2
            if re.search(r"\b20\d{2}\b", sent):
                score += 1
            if _FACT_MARKERS.search(sent):
                score += 1
            if "%" in sent or "MB" in sent or "GB" in sent or "ms" in sent or "$" in sent:
                score += 2
            if score >= 2:
                seen.add(key)
                candidates.append(
                    (
                        score,
                        AttributedFact(
                            statement=sent,
                            source_ref=source_ref,
                            page_number=sec.page_number,
                            section_label=sec.section_label,
                        ),
                    )
                )

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return [fact for _, fact in candidates[:max_facts]]
