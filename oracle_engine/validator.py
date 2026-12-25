"""
DARCK NEURAL CORE — Oracle Engine Validation (Phase 12)
Checks plans and evidence for structural correctness, module availability and
uncertainty consistency. Invalid results trigger a new analysis attempt.
"""

from __future__ import annotations

from typing import Dict, List

from .models import AttemptResult, OracleConfig, ValidationResult


def validate_attempt(attempt: AttemptResult, config: OracleConfig) -> ValidationResult:
    classification = attempt.classification
    plan = attempt.plan
    selection = attempt.selection
    checks: Dict[str, bool] = {}
    issues: List[str] = []

    checks["request_nonempty"] = bool(classification.request and classification.request.strip())
    if not checks["request_nonempty"]:
        issues.append("A kérés üres.")

    checks["intent_resolved"] = classification.intent not in ("ambiguous", "", None)
    if not checks["intent_resolved"]:
        issues.append("A kérés nem egyértelmű; pontosítás szükséges.")

    checks["confidence_sufficient"] = classification.confidence >= config.min_confidence
    if not checks["confidence_sufficient"]:
        issues.append(
            f"A bizonyosság ({classification.confidence:.2f}) a küszöb alatt van ({config.min_confidence:.2f})."
        )

    checks["plan_multi_step"] = len(plan) >= 3
    if not checks["plan_multi_step"]:
        issues.append("A végrehajtási terv nem többlepéses.")

    step_ids = {step.step_id for step in plan}
    missing_deps = sorted({dep for step in plan for dep in step.dependencies if dep not in step_ids})
    checks["dependencies_valid"] = not missing_deps
    if missing_deps:
        issues.append(f"Tartalmatlan plan-függvény: {', '.join(missing_deps)}.")

    checks["module_available"] = bool(selection and selection.available and selection.module != "clarification")
    if not checks["module_available"]:
        issues.append("A kiválasztott modul nem elérhető, ezért végrehajtás nem indítható.")

    malformed = [
        item for item in attempt.evidence
        if item.item_id is None or item.item_id <= 0 or not item.snippet.strip()
    ]
    checks["evidence_shape"] = not malformed
    if malformed:
        issues.append("A kontextusrekordok formátuma érvénytelen.")

    checks["language_supported"] = config.language == "hu"
    if not checks["language_supported"]:
        issues.append("A válasz nyelve nem támogatott.")

    uncertainty_reasons = list(classification.uncertainty_reasons)
    clarification = list(classification.clarification_questions)
    if classification.intent == "ambiguous":
        uncertainty_reasons.append("Az intenzitás nem azonosítható egyértelműen.")
        if not clarification:
            clarification.append("Kérlek, pontosítsd a célt és a várt kimenetet.")
        level = "high"
    elif classification.confidence < config.min_confidence:
        level = "medium"
    elif not attempt.evidence and classification.intent in ("knowledge_query", "memory_recall"):
        uncertainty_reasons.append("Nem találtak releváns rekordot a Vaultban vagy a Shadow Memoryben.")
        level = "medium"
    else:
        level = "low"

    if level == "high" and not clarification:
        clarification.append("Kérlek, pontosítsd a kérést.")
    checks["uncertainty_consistency"] = level != "high" or bool(clarification)
    if not checks["uncertainty_consistency"]:
        issues.append("A magas bizonytalanságnál hiányzik a pontosítási kérdés.")

    valid = all(checks.values())
    return ValidationResult(
        valid=valid,
        checks=checks,
        issues=issues,
        uncertainty_level=level,
        uncertainty_reasons=uncertainty_reasons[:4],
        clarification_questions=clarification[:2],
    )