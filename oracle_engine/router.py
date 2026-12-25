"""
DARCK NEURAL CORE — Oracle Engine Module Routing (Phase 12)
Selects real, registered project modules from intent and decomposition signals.
Only modules present in the active ModuleRegistry are considered available.
"""

from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

from .models import Classification, ModuleSelection, OracleConfig

# Capability map: every module named here exists in this repository.
CAPABILITIES: Dict[str, Dict[str, object]] = {
    "knowledge_vault": {
        "display_name": "Knowledge Vault",
        "intents": {"knowledge_query", "documentation"},
        "role": "tudásforrás és dokumentumok",
    },
    "shadow_memory": {
        "display_name": "Shadow Memory",
        "intents": {"memory_recall", "knowledge_query"},
        "role": "korábbi, jóváhagyott kontextus",
    },
    "code_intelligence": {
        "display_name": "Code Intelligence",
        "intents": {"code_analysis", "data_analysis"},
        "role": "kód és statikus adatelemzés",
    },
    "web_hunter": {
        "display_name": "Web Hunter",
        "intents": {"web_research"},
        "role": "nyilvános forráskeresés",
    },
    "deep_reader": {
        "display_name": "Deep Reader",
        "intents": {"documentation", "web_research"},
        "role": "dokumentum és oldal elemzése",
    },
    "oracle_engine": {
        "display_name": "Oracle Engine",
        "intents": {"planning", "general_assistance"},
        "role": "tervezés és döntéstámogatás",
    },
}

_AVAILABLE_STATES = {"operational", "degraded", "inactive"}


def _registry_names(registry) -> Dict[str, Dict[str, object]]:
    if registry is None:
        return {}
    try:
        items = registry.list_modules()
    except Exception:
        return {}
    result: Dict[str, Dict[str, object]] = {}
    for item in items:
        if isinstance(item, dict) and "name" in item:
            result[str(item["name"])] = item
    return result


def _module_available(name: str, registry) -> Tuple[bool, str]:
    records = _registry_names(registry)
    if name not in records:
        return False, "A modul nincs aktiválva a COGNITIVE CORE regiszterben."
    state = str(records[name].get("state", "unknown"))
    if state in _AVAILABLE_STATES:
        return True, f"A modul állapotua: {state}."
    return False, f"A modul nem elérhető (állapot: {state})."


def _intent_candidates(intent: str) -> List[str]:
    matches = [name for name, cap in CAPABILITIES.items() if intent in set(cap["intents"])]  # type: ignore[arg-type]
    # Deterministic ordering: project-specific capabilities first, then oracle itself.
    matches.sort(key=lambda name: (name == "oracle_engine", name))
    return matches


def _score_module(
    name: str,
    classification: Classification,
    subtasks: Sequence[object],
    registry,
    config: OracleConfig,
) -> Tuple[float, List[str]]:
    weight = float(config.module_weights.get(name, 1.0))
    score = weight
    rationale = [f"Súly a konfigurációból: {weight:.2f}."]

    available, reason = _module_available(name, registry)
    if available:
        score += 0.20
        rationale.append("A modul a regiszterben elérhető állapotban van.")
    else:
        score -= 1.0
        rationale.append(reason)

    hints = {getattr(subtask, "module_hint", "") for subtask in subtasks}
    if name in hints:
        score += 0.15
        rationale.append("A részfeladat bontás is jelöli a modult.")

    if classification.intent in set(CAPABILITIES.get(name, {}).get("intents", set())):  # type: ignore[arg-type]
        score += 0.10
        rationale.append("Az intenzitás a modul képességei között szerepel.")
    return score, rationale


def select_modules(
    classification: Classification,
    subtasks: Sequence[object],
    registry,
    config: OracleConfig,
) -> Tuple[ModuleSelection, List[ModuleSelection]]:
    """Pick one primary module and up to two supporting modules."""
    if classification.intent == "ambiguous" or not classification.intent:
        selection = ModuleSelection(
            module="clarification",
            display_name="Clarifikáció",
            role="válaszkérdés",
            score=0.0,
            available=False,
            rationale=["Nem egyértelmű a kérés, ezért egy modult nem szabad végrehajtani."],
        )
        return selection, []

    candidates = _intent_candidates(classification.intent)
    if not candidates:
        selection = ModuleSelection(
            module="clarification",
            display_name="Clarifikáció",
            role="válaszkérdés",
            score=0.0,
            available=False,
            rationale=["Nincs ismert modul képesség a megadott intenzitáshoz."],
        )
        return selection, []

    scored: List[Tuple[float, str, List[str]]] = []
    for name in candidates:
        score, rationale = _score_module(name, classification, subtasks, registry, config)
        scored.append((score, name, rationale))
    scored.sort(key=lambda item: (-item[0], item[1]))

    primary_name = scored[0][1]
    primary_available, primary_reason = _module_available(primary_name, registry)
    primary = ModuleSelection(
        module=primary_name,
        display_name=str(CAPABILITIES[primary_name]["display_name"]),
        role=str(CAPABILITIES[primary_name]["role"]),
        score=round(scored[0][0], 4),
        available=primary_available,
        rationale=scored[0][2][:4],
    )
    if not primary_available:
        primary.rationale.append("A modult nem sikerült elérhető állapotban azonosítani; kérés pontosítása szükséges.")

    supports: List[ModuleSelection] = []
    used = {primary_name}
    for score, name, rationale in scored[1:]:
        if len(supports) >= 2:
            break
        if name in used:
            continue
        available, _ = _module_available(name, registry)
        supports.append(
            ModuleSelection(
                module=name,
                display_name=str(CAPABILITIES[name]["display_name"]),
                role=str(CAPABILITIES[name]["role"]),
                score=round(score, 4),
                available=available,
                rationale=rationale[:3],
            )
        )
        used.add(name)

    if not primary.available:
        # Do not pretend an unavailable module can execute the request.
        primary = ModuleSelection(
            module="clarification",
            display_name="Clarifikáció",
            role="válaszkérdés",
            score=0.0,
            available=False,
            rationale=["A legjobb jelölt modul nem elérhető, ezért egyértelmítés szükséges."],
        )
        return primary, []
    return primary, supports