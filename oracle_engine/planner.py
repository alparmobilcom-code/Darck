"""
DARCK NEURAL CORE — Oracle Engine Planning (Phase 12)
Decomposes requests into subtasks and builds deterministic multi-step plans with
explicit dependency ordering. Plans describe operations; they never fake results.
"""

from __future__ import annotations

import re
from typing import List, Sequence, Tuple

from .analyzer import analyze_request
from .models import Classification, OracleConfig, PlanStep, Subtask
from .router import _intent_candidates

_SPLIT_RE = re.compile(r"\n+|;\s*|\s+majd\s+|\s+után\s+|\s+és\s+", re.IGNORECASE)


def _split_request(request: str, max_subtasks: int) -> List[str]:
    raw_parts = [part.strip(" .;:") for part in _SPLIT_RE.split(request or "")]
    fragments = [part for part in raw_parts if len(part) >= 4]
    seen: set[str] = set()
    unique: List[str] = []
    for fragment in fragments:
        key = fragment.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(fragment)
        if len(unique) >= max_subtasks:
            break
    return unique


def _fragment_action(fragment: str, fallback_intent: str, config: OracleConfig) -> Subtask:
    classified = analyze_request(fragment, config, attempt=1)
    intent = classified.intent if classified.intent != "ambiguous" else fallback_intent
    candidates = _intent_candidates(intent)
    hint = candidates[0] if candidates else ""
    return Subtask(
        subtask_id="",
        action=fragment[:300],
        intent=intent,
        dependencies=[],
        module_hint=hint,
    )


def decompose_request(
    request: str,
    classification: Classification,
    config: OracleConfig,
) -> List[Subtask]:
    """Break a request into bounded subtasks; complex requests get real fragments."""
    fallback_intent = classification.intent if classification.intent != "ambiguous" else "general_assistance"
    fragments = _split_request(request, config.max_subtasks)

    if len(fragments) < 2:
        if classification.complexity == "complex":
            fragments = [
                "A kérés pontosítása és a sikeres kritérium meghatározása",
                "Kontextus és releváns tudás összegyűjtése",
                "Megoldási terv elkészítése és a végrehajtás kialakítása",
                "Eredmény ellenőrzése és bizonytalanság értékelése",
            ]
        else:
            fragments = [request.strip() or "A kérés megértése"]

    subtasks: List[Subtask] = []
    for index, fragment in enumerate(fragments[: config.max_subtasks], start=1):
        subtask = _fragment_action(fragment, fallback_intent, config)
        subtask.subtask_id = f"subtask_{index}"
        subtask.dependencies = [f"subtask_{index - 1}"] if index > 1 else []
        subtasks.append(subtask)
    return subtasks


def _step(
    step_id: str,
    kind: str,
    action: str,
    hu_text: str,
    module: str,
    intent: str,
    dependencies: Sequence[str],
    retryable: bool = False,
) -> PlanStep:
    return PlanStep(
        step_id=step_id,
        kind=kind,
        action=action,
        hu_text=hu_text,
        module=module,
        intent=intent,
        dependencies=list(dependencies),
        retryable=retryable,
    )


def build_plan(
    classification: Classification,
    subtasks: Sequence[Subtask],
    selection,
    config: OracleConfig,
    include_context: bool = True,
) -> List[PlanStep]:
    """Build a deterministic multi-step plan; dependencies always point backwards."""
    module = selection.module if selection is not None else "oracle_engine"
    intent = classification.intent if classification.intent != "ambiguous" else "general_assistance"
    steps: List[PlanStep] = []

    if include_context:
        steps.append(
            _step(
                "step_1_vault",
                "retrieve_context",
                "knowledge_vault.search_knowledge",
                "Knowledge Vaultban keresünk releváns, ellenőrzött tudást a kérés kulcsszavaival.",
                "knowledge_vault",
                intent,
                [],
            )
        )
        steps.append(
            _step(
                "step_2_memory",
                "retrieve_context",
                "shadow_memory.search_memories",
                "Shadow Memoryben visszakeressük a korábbi, jóváhagyott kontextust.",
                "shadow_memory",
                intent,
                [],
            )
        )
        analysis_deps = ["step_1_vault", "step_2_memory"]
    else:
        steps.append(
            _step(
                "step_1_analysis",
                "analyze",
                "oracle_engine.analyze",
                "A kérést elemzöm, részfeladatokra bontom és megoldási irányt alakítom ki.",
                "oracle_engine",
                intent,
                [],
            )
        )
        analysis_deps = ["step_1_analysis"]

    steps.append(
        _step(
            f"step_{len(steps) + 1}_execution",
            "execute",
            f"{module}.execute",
            "A kiválasztott modul végrehajtja vagy delegálja a feladatot; az ORACLE eredményt nem pótolja.",
            module,
            intent,
            analysis_deps,
        )
    )
    execution_id = steps[-1].step_id

    steps.append(
        _step(
            f"step_{len(steps) + 1}_validation",
            "validate",
            "oracle_engine.validate",
            "Az eredményt ellenőrzöm: hiányosságok, bizonytalanság és tényleges kontextusvizsgálat.",
            "oracle_engine",
            intent,
            [execution_id],
        )
    )
    validation_id = steps[-1].step_id

    steps.append(
        _step(
            f"step_{len(steps) + 1}_retry",
            "retry",
            "oracle_engine.reanalyze",
            f"Ha az ellenőrzés hiányt talál, új elemzési kísérlet fut (legfeljebb {config.max_attempts} kísérlet).",
            "oracle_engine",
            intent,
            [validation_id],
            retryable=True,
        )
    )
    return steps


def plan_with_subtasks(
    request: str,
    classification: Classification,
    selection,
    config: OracleConfig,
    include_context: bool = True,
) -> Tuple[List[Subtask], List[PlanStep]]:
    subtasks = decompose_request(request, classification, config)
    plan = build_plan(classification, subtasks, selection, config, include_context=include_context)
    return subtasks, plan