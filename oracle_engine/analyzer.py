"""
DARCK NEURAL CORE — Oracle Engine Request Analysis (Phase 12)
Deterministic intent/complexity/uncertainty classification using explicit linguistic
signals. No generative model and no canned answers are used.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Dict, List, Optional, Tuple

from .models import Classification, OracleConfig

# Each keyword is counted at most once per intent. Weights are explicit and auditable.
_INTENT_RULES: Dict[str, List[Tuple[str, int]]] = {
    "knowledge_query": [
        ("knowledge vault", 3),
        ("milyen tudás", 3),
        ("tudásbázis", 3),
        ("tudás", 3),
        ("tudatot", 2),
        ("tudásod", 2),
        ("ismertetés", 2),
        ("ismertetes", 2),
        ("mi az", 2),
        ("mit tud", 2),
        ("definíció", 2),
        ("jellemző", 1),
        ("hogyan kapcsolódik", 2),
        ("dokumentum", 1),
        ("a vault", 2),
    ],
    "memory_recall": [
        ("emlékezz", 3),
        ("emlékezés", 3),
        ("korábban", 2),
        ("már mondtad", 3),
        ("memóriába", 3),
        ("korábbi beszélgetés", 3),
        ("kontextus", 2),
        ("previous conversation", 3),
        ("remember", 3),
        ("earlier", 2),
    ],
    "code_analysis": [
        ("kódrészlet", 3),
        ("hibajelenség", 3),
        ("hibát", 3),
        ("hiba", 2),
        ("javítás", 2),
        ("javasolt javítás", 3),
        ("teszt", 2),
        ("refaktor", 3),
        ("szkenneld", 3),
        ("scan", 2),
        ("kód", 2),
        ("függőség", 2),
        ("function", 2),
        ("problémát", 2),
        ("bug", 3),
        ("analyze", 2),
    ],
    "web_research": [
        ("kutatás", 3),
        ("hivatalos", 2),
        ("internetről", 3),
        ("forrás", 2),
        ("web", 2),
        ("research", 3),
        ("search", 2),
        ("article", 2),
        ("új információ", 3),
    ],
    "documentation": [
        ("dokumentáció", 3),
        ("dokumentál", 3),
        ("readme", 3),
        ("leírás", 2),
        ("documentation", 3),
        ("docs", 2),
        ("leírn", 2),
    ],
    "planning": [
        ("terv", 3),
        ("tervezd", 3),
        ("lépés", 2),
        ("folyamat", 2),
        ("menetrend", 2),
        ("plan", 3),
        ("roadmap", 3),
        ("stratégia", 3),
        ("megoldást", 2),
        ("döntés", 2),
    ],
    "data_analysis": [
        ("adat", 2),
        ("statisztika", 3),
        ("elemzés", 3),
        ("elemz", 2),
        ("grafikon", 3),
        ("dataset", 3),
        ("data", 2),
        ("számol", 2),
        ("minta", 1),
    ],
    "general_assistance": [
        ("segíts", 2),
        ("segítség", 2),
        ("mit tudsz", 2),
        ("mi tudsz", 2),
        ("help", 2),
        ("info", 1),
    ],
}

_AMBIGUOUS_CUES = ("valamit", "valami", "csak egy kérésem van")
_UNCERTAINTY_CUES = (
    "talán",
    "valószínűleg",
    "valoszinuleg",
    "nem biztos",
    "nem tudom",
    "lehetséges",
)

_HUNGARIAN_RE = re.compile(r"[áéíóöőúüű]")
_HUNGARIAN_MARKERS = ("és", "nem", "van", "hogy", "mit", "mikor", "hogyan", "egy", "ez")
_FILE_PATH_RE = re.compile(r"[\w\-.\\/\\:]+\\.(?:py|js|ts|json|md|txt|css|html|yml|yaml)\b", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s\"')]+", re.IGNORECASE)
_QUOTED_RE = re.compile(r"[\"“]([^\"”]{2,200})[\"”]")
_NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s?(?:%|mb|gb|kb|mp|s|m|n)?\b", re.IGNORECASE)
_NUMBERED_RE = re.compile(r"(?:^|\n)\s*(?:\d+[.)]|[-*])\s+")


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "").lower()
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).replace("ł", "l")


def _contains(folded_text: str, keyword: str) -> bool:
    return _fold(keyword) in folded_text


def _extract_entities(request: str) -> Dict[str, List[str]]:
    return {
        "quoted": _QUOTED_RE.findall(request)[:10],
        "file_paths": _FILE_PATH_RE.findall(request)[:10],
        "urls": _URL_RE.findall(request)[:10],
        "numbers": [m.group(0).strip() for m in _NUMBER_RE.finditer(request) if m.group(0).strip()][:20],
    }


def _looks_hungarian(request: str) -> bool:
    if _HUNGARIAN_RE.search(request):
        return True
    folded = _fold(request)
    return sum(1 for marker in _HUNGARIAN_MARKERS if marker in folded) >= 2


def _is_ambiguous(
    request: str,
    best_intent: str,
    best_score: float,
    second_score: float,
    broaden: bool,
) -> bool:
    if best_intent == "general_assistance" and best_score < 3:
        return True
    if best_score < (1.5 if broaden else 2.0):
        return True
    if best_intent == "ambiguous":
        return True
    if second_score > 0 and (best_score - second_score) < 1.0 and best_score < 4:
        return True
    lowered = request.strip().lower()
    if any(cue in lowered for cue in _AMBIGUOUS_CUES) and best_score < 2.0:
        return True
    return False


def _clarity_questions(request: str, intent: str) -> List[str]:
    folded = _fold(request)
    if _contains(folded, "kód") or _contains(folded, "kod") or _contains(folded, "hiba") or _contains(folded, "hibat"):
        return ["Melyik fájl vagy kódrészletet kell elemezni, és milyen hibát/eredményt keresel?"]
    if _contains(folded, "terv") or _contains(folded, "tervezd") or _contains(folded, "plan"):
        return ["Mi a céldöntés, a sikeres kritérium és a rendelkezésre álló időkeret?"]
    if _contains(folded, "adat") or _contains(folded, "elemzés") or _contains(folded, "elemzes"):
        return ["Milyen adatot/forrást használjunk, és milyen kimenetet kérünk?"]
    if intent == "memory_recall":
        return ["Melyik projektet, beszélgetést vagy időszakot kell visszakeresni?"]
    return [
        "Mi a konkrét cél és a várt kimenet?",
        "Van-e korábbi kontextus vagy dokumentum, amelyet figyelembe kell venni?",
    ]


def analyze_request(
    request: str,
    config: OracleConfig,
    attempt: int = 1,
    previous: Optional[Classification] = None,
) -> Classification:
    """Classify a request using explicit keyword/complexity/uncertainty signals."""
    cleaned = (request or "").strip()
    folded = _fold(cleaned)
    broaden = bool(attempt > 1 and config.retry_broaden)

    scores: Dict[str, float] = {intent: 0.0 for intent in _INTENT_RULES}
    signals: Dict[str, List[str]] = {intent: [] for intent in _INTENT_RULES}
    for intent, rules in _INTENT_RULES.items():
        for keyword, weight in rules:
            if _contains(folded, keyword) and keyword not in signals[intent]:
                scores[intent] += weight
                signals[intent].append(keyword)

    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    best_intent, best_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0

    ambiguity = _is_ambiguous(cleaned, best_intent, best_score, second_score, broaden)
    if ambiguity:
        intent = "ambiguous"
        confidence = 0.18 if best_score < 2 else 0.32
    else:
        intent = best_intent
        confidence = min(0.95, 0.45 + 0.10 * min(best_score, 5))
        if best_score >= 6:
            confidence = min(0.98, confidence + 0.05)

    uncertainty_reasons: List[str] = []
    for cue in _UNCERTAINTY_CUES:
        if _contains(folded, cue):
            uncertainty_reasons.append(f"A kérésben bizonytalanságjelző van: „{cue}”.")
            break
    if intent == "ambiguous":
        uncertainty_reasons.append("A megadott szöveg nem elég egyértelmű a modul és a végrehajtási sorrend kijelöléséhez.")
    if broaden and previous is not None and previous.intent != intent:
        uncertainty_reasons.append("A bővített elemzés más irányú jelölést kapott; ez ellenőrizendő.")

    if intent == "ambiguous":
        confidence = min(confidence, 0.35)

    complexity = _estimate_complexity(cleaned, folded, ranked, ambiguity)
    entities = _extract_entities(cleaned)
    language = "hu" if _looks_hungarian(cleaned) else "en"
    questions = _clarity_questions(cleaned, intent) if intent == "ambiguous" else []

    signal_list: List[str] = []
    for intent_name, matched in signals.items():
        if intent_name == intent and matched:
            signal_list.extend(matched[:4])
    if not signal_list and intent == "ambiguous":
        signal_list = ["nincs elég egyértelmű kulcsszó"]

    return Classification(
        request=cleaned,
        intent=intent,
        confidence=round(float(confidence), 4),
        complexity=complexity,
        language=language,
        signals=signal_list[:8],
        uncertainty_reasons=uncertainty_reasons[:4],
        entities=entities,
        clarification_questions=questions,
    )


def _estimate_complexity(
    request: str,
    folded: str,
    ranked: List[Tuple[str, float]],
    ambiguity: bool,
) -> str:
    cues = 0
    if _NUMBERED_RE.search(request):
        cues += 1
    if re.search(r"\bmajd\b|\bután\b|\banélkül hogy\b", folded):
        cues += 1
    if folded.count("és") >= 2:
        cues += 1
    actions = sum(
        1
        for verb in (
            "vizsgald",
            "talald",
            "javasold",
            "irj",
            "ellenorizd",
            "javitsd",
            "keress",
            "tervezd",
            "dokumentalj",
        )
        if re.search(rf"(?<![a-z]){verb}(?![a-z])", folded)
    )
    if actions >= 3:
        cues += 1
    if re.search(r"\bezekert|utána|sorrendet|multistep|több lépés", folded):
        cues += 1
    if len(request) > 220:
        cues += 1
    distinct_intents = sum(1 for _, score in ranked[:3] if score >= 2)
    if distinct_intents >= 2:
        cues += 1
    if ambiguity:
        cues = max(cues, 1)

    if cues >= 2 or len(request) > 300 or distinct_intents >= 3:
        return "complex"
    if cues == 1 or len(request) > 140 or distinct_intents == 2:
        return "moderate"
    return "simple"