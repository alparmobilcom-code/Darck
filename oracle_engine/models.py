"""
DARCK NEURAL CORE — Oracle Engine Data Models & Configuration (Phase 12)
Defines the analysis, decomposition, planning, routing, validation and decision-log
contracts used by the ORACLE ENGINE cognitive decision-support module.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

INTENTS = (
    "knowledge_query",
    "memory_recall",
    "code_analysis",
    "web_research",
    "documentation",
    "planning",
    "data_analysis",
    "general_assistance",
    "ambiguous",
)
COMPLEXITIES = ("simple", "moderate", "complex")
UNCERTAINTY_LEVELS = ("low", "medium", "high")
DECISION_STATUSES = ("ok", "needs_clarification", "degraded", "error")
ANALYSIS_METHOD = "rule_based_heuristics"

INTENT_LABELS_HU = {
    "knowledge_query": "tudásbontás / tudáskérdés",
    "memory_recall": "emlékutmutatás / korábbi kontextus",
    "code_analysis": "kód- és hibaelemzés",
    "web_research": "nyilvános forrásalapú kutatás",
    "documentation": "dokumentáció és leírás",
    "planning": "tervezés és döntéstámogatás",
    "data_analysis": "adatelemzés",
    "general_assistance": "általános segítségkérés",
    "ambiguous": "azonosítatlan / egyértelmítendő kérés",
}

COMPLEXITY_LABELS_HU = {
    "simple": "egyszerű",
    "moderate": "közepesen összetett",
    "complex": "összetett",
}

UNCERTAINTY_LABELS_HU = {
    "low": "alacsony",
    "medium": "közepes",
    "high": "magas",
}

DECISION_STATUS_LABELS_HU = {
    "ok": "sikeres elemzés és terv",
    "needs_clarification": "több információ kell",
    "degraded": "limittált elemzés",
    "error": "elemzési hiba",
}


@dataclass
class OracleConfig:
    """Configuration for the Oracle Engine decision log and analysis limits."""

    db_path: str = "data/oracle_engine/decisions.db"
    config_file: str = "config/oracle_engine.json"
    base_dir: str = field(default_factory=lambda: str(Path(__file__).resolve().parent.parent))
    max_request_chars: int = 4000
    max_attempts: int = 3
    min_confidence: float = 0.45
    evidence_limit: int = 3
    memory_limit: int = 3
    vault_limit: int = 3
    max_subtasks: int = 6
    language: str = "hu"
    include_context: bool = True
    retry_broaden: bool = True
    response_max_evidence_chars: int = 600
    module_weights: Dict[str, float] = field(
        default_factory=lambda: {
            "knowledge_vault": 1.0,
            "shadow_memory": 1.0,
            "code_intelligence": 1.0,
            "web_hunter": 1.0,
            "deep_reader": 0.9,
            "oracle_engine": 0.8,
        }
    )

    def resolved_db_path(self) -> Path:
        path = Path(self.db_path)
        return path if path.is_absolute() else Path(self.base_dir) / path

    def resolved_config_path(self) -> Path:
        path = Path(self.config_file)
        return path if path.is_absolute() else Path(self.base_dir) / path

    def validate(self) -> None:
        if not str(self.db_path or "").strip():
            raise ValueError("db_path cannot be empty.")
        if self.max_request_chars < 1:
            raise ValueError("max_request_chars must be positive.")
        if self.max_attempts < 1 or self.max_attempts > 10:
            raise ValueError("max_attempts must be between 1 and 10.")
        if not (0.0 <= self.min_confidence <= 1.0):
            raise ValueError("min_confidence must be between 0.0 and 1.0.")
        if self.evidence_limit < 1 or self.memory_limit < 1 or self.vault_limit < 1:
            raise ValueError("Evidence limits must be positive.")
        if self.max_subtasks < 1 or self.max_subtasks > 20:
            raise ValueError("max_subtasks must be between 1 and 20.")
        if self.language != "hu":
            raise ValueError("Only Hungarian (hu) response language is supported.")
        for name, weight in self.module_weights.items():
            if weight < 0:
                raise ValueError(f"module_weights['{name}'] must be non-negative.")

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["resolved_db_path"] = str(self.resolved_db_path())
        data["resolved_config_path"] = str(self.resolved_config_path())
        return data


def load_oracle_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
) -> OracleConfig:
    """Load Oracle config with defaults -> JSON file -> DNC_ORACLE_DB_PATH env precedence."""
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = OracleConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.exists():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Oracle config file {target} must contain a JSON object.")
        allowed = set(OracleConfig.__dataclass_fields__.keys())
        for key, value in payload.items():
            if key in allowed and key != "base_dir":
                setattr(cfg, key, value)
        cfg.config_file = str(target)

    env_db = os.environ.get("DNC_ORACLE_DB_PATH", "").strip()
    if env_db:
        cfg.db_path = env_db

    cfg.validate()
    return cfg


@dataclass
class Classification:
    """Result of intent, complexity and uncertainty analysis of a request."""

    request: str
    intent: str
    confidence: float
    complexity: str
    language: str
    signals: List[str] = field(default_factory=list)
    uncertainty_reasons: List[str] = field(default_factory=list)
    entities: Dict[str, List[str]] = field(default_factory=dict)
    clarification_questions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "request": self.request,
            "intent": self.intent,
            "intent_label_hu": INTENT_LABELS_HU.get(self.intent, self.intent),
            "confidence": round(float(self.confidence), 4),
            "confidence_label_hu": _confidence_label(self.confidence),
            "complexity": self.complexity,
            "complexity_label_hu": COMPLEXITY_LABELS_HU.get(self.complexity, self.complexity),
            "language": self.language,
            "signals": list(self.signals),
            "uncertainty_reasons": list(self.uncertainty_reasons),
            "entities": {k: list(v) for k, v in self.entities.items()},
            "clarification_questions": list(self.clarification_questions),
        }


@dataclass
class Subtask:
    """A user-facing or analysis work unit derived from the request."""

    subtask_id: str
    action: str
    intent: str
    dependencies: List[str] = field(default_factory=list)
    module_hint: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "subtask_id": self.subtask_id,
            "action": self.action,
            "intent": self.intent,
            "intent_label_hu": INTENT_LABELS_HU.get(self.intent, self.intent),
            "dependencies": list(self.dependencies),
            "module_hint": self.module_hint,
        }


@dataclass
class PlanStep:
    """One deterministic step of a multi-step execution plan."""

    step_id: str
    kind: str
    action: str
    hu_text: str
    module: str
    intent: str
    dependencies: List[str] = field(default_factory=list)
    retryable: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "kind": self.kind,
            "action": self.action,
            "hu_text": self.hu_text,
            "module": self.module,
            "intent": self.intent,
            "dependencies": list(self.dependencies),
            "retryable": self.retryable,
        }


@dataclass
class ModuleSelection:
    """A chosen internal module plus scoring rationale."""

    module: str
    display_name: str
    role: str
    score: float
    available: bool
    rationale: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "module": self.module,
            "display_name": self.display_name,
            "role": self.role,
            "score": round(float(self.score), 4),
            "available": self.available,
            "rationale": list(self.rationale),
        }


@dataclass
class EvidenceItem:
    """A real record retrieved from Knowledge Vault or Shadow Memory."""

    source: str
    item_id: int
    title: str
    snippet: str
    kind: str
    verification_status: str = "unverified"
    confidence: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "item_id": self.item_id,
            "title": self.title,
            "snippet": self.snippet,
            "kind": self.kind,
            "verification_status": self.verification_status,
            "confidence": round(float(self.confidence), 4),
        }


@dataclass
class ValidationResult:
    """Outcome of checking an analysis/plan before it is returned as trustworthy."""

    valid: bool
    checks: Dict[str, bool] = field(default_factory=dict)
    issues: List[str] = field(default_factory=list)
    uncertainty_level: str = "low"
    uncertainty_reasons: List[str] = field(default_factory=list)
    clarification_questions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "checks": dict(self.checks),
            "issues": list(self.issues),
            "uncertainty_level": self.uncertainty_level,
            "uncertainty_label_hu": UNCERTAINTY_LABELS_HU.get(self.uncertainty_level, self.uncertainty_level),
            "uncertainty_reasons": list(self.uncertainty_reasons),
            "clarification_questions": list(self.clarification_questions),
        }


@dataclass
class AttemptResult:
    """One complete analysis attempt (classification, subtasks, plan, routing, evidence, validation)."""

    attempt: int
    query: str
    classification: Classification
    subtasks: List[Subtask]
    plan: List[PlanStep]
    selection: ModuleSelection
    evidence: List[EvidenceItem]
    validation: ValidationResult
    context_available: Dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "attempt": self.attempt,
            "query": self.query,
            "classification": self.classification.to_dict(),
            "subtasks": [s.to_dict() for s in self.subtasks],
            "plan": [p.to_dict() for p in self.plan],
            "selected_module": self.selection.to_dict(),
            "evidence": [e.to_dict() for e in self.evidence],
            "validation": self.validation.to_dict(),
            "context_available": dict(self.context_available),
        }


@dataclass
class DecisionRecord:
    """A persisted Oracle Engine decision with every analysis attempt."""

    decision_id: str
    request: str
    actor: str
    status: str
    attempts: List[AttemptResult]
    final: Dict[str, Any]
    created_at: str
    retry_of: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "request": self.request,
            "actor": self.actor,
            "status": self.status,
            "status_label_hu": DECISION_STATUS_LABELS_HU.get(self.status, self.status),
            "attempts": [a.to_dict() for a in self.attempts],
            "final": self.final,
            "retry_of": self.retry_of,
            "created_at": self.created_at,
        }


def _confidence_label(confidence: float) -> str:
    if confidence >= 0.85:
        return "magas"
    if confidence >= 0.60:
        return "közepes"
    if confidence >= 0.40:
        return "alacsony"
    return "nagyon_alacsony"