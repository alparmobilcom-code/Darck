"""
DARCK NEURAL CORE — Oracle Engine Service (Phase 12)
Orchestrates analysis, decomposition, planning, module routing, Knowledge Vault /
Shadow Memory retrieval, validation, retry attempts and the decision log.
All user-facing text is Hungarian; identifiers and state keys remain technical.
"""

from __future__ import annotations

import re
import threading
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from .analyzer import _fold, analyze_request
from .models import (
    ANALYSIS_METHOD,
    COMPLEXITY_LABELS_HU,
    DECISION_STATUS_LABELS_HU,
    INTENT_LABELS_HU,
    UNCERTAINTY_LABELS_HU,
    AttemptResult,
    DecisionRecord,
    EvidenceItem,
    OracleConfig,
    ValidationResult,
)
from .planner import build_plan, decompose_request
from .router import select_modules
from .storage import DecisionStore
from .validator import validate_attempt

_WORD_RE = re.compile(r"\w+", re.UNICODE)


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _shorten(value: str, limit: int) -> str:
    text = (value or "").strip()
    return text if len(text) <= limit else text[: max(0, limit - 1)] + "…"


class OracleEngineService:
    """Decision-support service backed by real modules and a persisted decision log."""

    def __init__(
        self,
        config: OracleConfig,
        registry=None,
        vault=None,
        memory=None,
        logger=None,
        event_bus=None,
        store: Optional[DecisionStore] = None,
    ) -> None:
        self.config = config
        self.registry = registry
        self.vault = vault
        self.memory = memory
        self._logger = logger
        self._event_bus = event_bus
        self._store = store or DecisionStore(config.resolved_db_path())
        self._lock = threading.RLock()
        self._started_at = _now()
        self._closed = False
        self._emit("oracle.engine.ready", {
            "db_path": str(self._store.db_path),
            "max_attempts": self.config.max_attempts,
            "method": ANALYSIS_METHOD,
        })

    # ------------------------------------------------------------------
    # Public analysis API
    # ------------------------------------------------------------------
    def analyze(
        self,
        request: str,
        max_attempts: Optional[int] = None,
        include_context: bool = True,
        actor: str = "user",
        start_attempt: int = 1,
        retry_of: Optional[str] = None,
    ) -> Dict[str, Any]:
        cleaned = (request or "").strip()
        if not cleaned:
            return {
                "ok": False,
                "status": "error",
                "status_label_hu": "elemzési hiba",
                "message_hu": "A kérés üres. Kérlek, adj meg egy konkrét feladatot.",
                "error": "empty_request",
            }
        if len(cleaned) > self.config.max_request_chars:
            return {
                "ok": False,
                "status": "error",
                "status_label_hu": "elemzési hiba",
                "message_hu": f"A kérés túl hosszú ({len(cleaned)} karakter). A maximális hossz {self.config.max_request_chars} karakter.",
                "error": "request_too_long",
            }

        limit = min(int(max_attempts or self.config.max_attempts), self.config.max_attempts)
        start = max(1, int(start_attempt))
        if start > limit:
            return {
                "ok": False,
                "status": "error",
                "status_label_hu": "elemzési hiba",
                "message_hu": "Nincs több elemzési kísérlet az elkészült döntéshez.",
                "error": "no_attempts_left",
            }

        with self._lock:
            previous = None
            attempts: List[AttemptResult] = []
            supports_by_attempt: Dict[int, List[Any]] = {}
            final: Optional[AttemptResult] = None
            errors: List[str] = []

            for number in range(start, limit + 1):
                classification = analyze_request(cleaned, self.config, attempt=number, previous=previous)
                subtasks = decompose_request(cleaned, classification, self.config)
                selection, supports = select_modules(classification, subtasks, self.registry, self.config)
                supports_by_attempt[number] = supports
                query = self._build_query(cleaned, classification)
                evidence, context_available, gather_errors = self._gather_evidence(
                    query, cleaned, include_context
                )
                errors.extend(gather_errors)
                plan = build_plan(classification, subtasks, selection, self.config, include_context=include_context)
                attempt = AttemptResult(
                    attempt=number,
                    query=query,
                    classification=classification,
                    subtasks=subtasks,
                    plan=plan,
                    selection=selection,
                    evidence=evidence,
                    validation=ValidationResult(valid=False, issues=["pending validation"]),
                    context_available=context_available,
                )
                attempt.validation = validate_attempt(attempt, self.config)
                attempts.append(attempt)
                previous = classification
                if attempt.validation.valid:
                    final = attempt
                    break

            if final is None:
                final = attempts[-1]

            status = self._status_for(final)
            if errors and status == "ok" and final.classification.intent in ("knowledge_query", "memory_recall") and not final.evidence:
                status = "degraded"

            selected_modules = [final.selection.to_dict()]
            for support in supports_by_attempt.get(final.attempt, []):
                if support.module not in {item["module"] for item in selected_modules}:
                    selected_modules.append(support.to_dict())

            uncertainty = {
                "level": final.validation.uncertainty_level,
                "label_hu": UNCERTAINTY_LABELS_HU.get(final.validation.uncertainty_level, final.validation.uncertainty_level),
                "reasons": final.validation.uncertainty_reasons,
                "clarification_questions": final.validation.clarification_questions,
            }
            message = self._build_message(final, selected_modules, status, errors)
            final_payload = {
                "status": status,
                "status_label_hu": DECISION_STATUS_LABELS_HU.get(status, status),
                "message_hu": message,
                "analysis": final.to_dict(),
                "selected_module": final.selection.to_dict(),
                "selected_modules": selected_modules,
                "subtasks": [item.to_dict() for item in final.subtasks],
                "plan": [step.to_dict() for step in final.plan],
                "evidence": [item.to_dict() for item in final.evidence],
                "uncertainty": uncertainty,
                "clarification_questions": final.validation.clarification_questions,
                "execution": {
                    "required": True,
                    "performed": False,
                    "module": final.selection.module,
                    "note_hu": "A terv végrehajtási lépése a kiválasztott modulon keresztül hajtódik végre; az ORACLE eredményt nem pótolja.",
                },
                "errors": errors,
                "method": ANALYSIS_METHOD,
                "limitations": self._limitations(),
            }

            record = DecisionRecord(
                decision_id=f"oracle-{uuid4().hex[:12]}",
                request=cleaned,
                actor=actor or "user",
                status=status,
                attempts=attempts,
                final=final_payload,
                created_at=_now(),
                retry_of=retry_of,
            )
            self._store.record(record)
            self._emit("oracle.decision", {
                "decision_id": record.decision_id,
                "status": status,
                "attempts": len(attempts),
                "selected_module": final.selection.module,
                "retry_of": retry_of,
            })
            self._log("INFO", "Oracle decision recorded", decision_id=record.decision_id, status=status)
            result = record.to_dict()
            result["ok"] = True
            return result

    # ------------------------------------------------------------------
    # Decision log API
    # ------------------------------------------------------------------
    def decisions(self, limit: int = 50) -> Dict[str, Any]:
        return {"ok": True, "items": self._store.list(limit), "stats": self._store.stats()}

    def get_decision(self, decision_id: str) -> Dict[str, Any]:
        record = self._store.get(decision_id)
        if record is None:
            return {"ok": False, "error": "A döntés nem található."}
        return {"ok": True, "decision": record}

    def retry_decision(
        self,
        decision_id: str,
        include_context: bool = True,
        actor: str = "user",
    ) -> Dict[str, Any]:
        record = self._store.get(decision_id)
        if record is None:
            return {"ok": False, "error": "not_found", "message_hu": "A döntés nem található."}
        attempts = record.get("attempts") or []
        return self.analyze(
            record.get("request", ""),
            include_context=include_context,
            actor=actor,
            start_attempt=1,
            retry_of=decision_id,
        )

    def status(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "module": "oracle_engine",
            "phase": "12",
            "operational": True,
            "status": "operational",
            "method": ANALYSIS_METHOD,
            "model": "explicit rule-based heuristics; no generative model",
            "config": self.config.to_public_dict(),
            "dependencies": {
                "registry": self.registry is not None,
                "knowledge_vault": self.vault is not None,
                "shadow_memory": self.memory is not None,
            },
            "stats": self._store.stats(),
            "started_at": self._started_at,
            "limitations": self._limitations(),
            "not_implemented": self._not_implemented(),
        }

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._store.close()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _build_query(self, request: str, classification) -> str:
        parts: List[str] = []
        if classification.intent != "ambiguous":
            parts.extend(classification.signals[:4])
        for key in ("quoted", "file_paths", "urls"):
            parts.extend(classification.entities.get(key, [])[:2])
        focused = " ".join(part for part in dict.fromkeys(parts) if part)
        return _shorten(focused or request, 500)

    def _salient_tokens(self, request: str) -> List[str]:
        stopwords = {
            "milyen", "mi", "van", "hogy", "mit", "mikor", "hol", "miert", "mert",
            "a", "az", "egy", "ezt", "ezek", "ehhez", "hogyan", "mondd", "mondja",
            "kerdez", "kérdez", "keszits", "készits", "osszefoglal", "összefoglal",
            "ellenorizd", "valami", "valaki", "szamra", "számra", "nezd", "néz",
            "meg", "adj", "adjon", "kap", "kapjon", "utan", "majd", "legyen",
            "defini", "magyaraz", "magyaráz", "mutasd", "mutassa", "ir", "irjon",
            "hozza", "szamol", "számol", "vegre", "tekintsd", "rabl",
        }
        tokens: List[str] = []
        for word in _WORD_RE.findall((request or "").lower()):
            folded = _fold(word)
            if len(folded) < 5 or folded in stopwords:
                continue
            if folded not in tokens:
                tokens.append(folded)
            if len(tokens) >= 10:
                break
        return tokens

    def _search_with_fallback(
        self,
        searcher,
        focused_query: str,
        request: str,
        limit: int,
    ) -> List[Dict[str, Any]]:
        limit = max(1, int(limit))
        results: List[Dict[str, Any]] = []
        seen: set[str] = set()

        def add(items: List[Dict[str, Any]]) -> None:
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                key = str(item.get("item_id") or item.get("memory_id") or id(item))
                if key in seen:
                    continue
                seen.add(key)
                results.append(item)

        add(searcher(focused_query, limit))
        if results:
            return results[:limit]
        for token in self._salient_tokens(request):
            add(searcher(token, max(1, limit - len(results))))
            if len(results) >= limit:
                break
        if not results:
            add(searcher(request, limit))
        return results[:limit]

    def _gather_evidence(
        self,
        query: str,
        request: str,
        include_context: bool,
    ) -> Tuple[List[EvidenceItem], Dict[str, bool], List[str]]:
        available = {
            "knowledge_vault": self.vault is not None,
            "shadow_memory": self.memory is not None,
        }
        evidence: List[EvidenceItem] = []
        errors: List[str] = []
        if not include_context:
            return evidence, available, errors

        if self.vault is not None:
            try:
                raw_items = self._search_with_fallback(
                    lambda q, lim: self.vault.search_knowledge(q, limit=lim).get("items", []),
                    query,
                    request,
                    self.config.vault_limit,
                )
                for item in raw_items:
                    content = str(item.get("content") or item.get("summary") or "")
                    if not content.strip():
                        continue
                    evidence.append(
                        EvidenceItem(
                            source="knowledge_vault",
                            item_id=int(item.get("item_id") or 0),
                            title=str(item.get("title") or "Átnevezett tudás"),
                            snippet=_shorten(content, self.config.response_max_evidence_chars),
                            kind="knowledge",
                            verification_status=str(item.get("verification_status") or "unverified"),
                            confidence=float(item.get("confidence") or 0.0),
                        )
                    )
            except Exception as exc:
                available["knowledge_vault"] = False
                errors.append(f"Knowledge Vault lekérdezés sikertelen: {type(exc).__name__}.")
        if self.memory is not None:
            try:
                raw_items = self._search_with_fallback(
                    lambda q, lim: self.memory.search_memories(q, limit=lim).get("items", []),
                    query,
                    request,
                    self.config.memory_limit,
                )
                for item in raw_items:
                    content = str(item.get("content") or "")
                    if not content.strip():
                        continue
                    evidence.append(
                        EvidenceItem(
                            source="shadow_memory",
                            item_id=int(item.get("memory_id") or 0),
                            title=str(item.get("title") or "Memória"),
                            snippet=_shorten(content, self.config.response_max_evidence_chars),
                            kind="memory",
                            verification_status="approved" if item.get("approval") else "unverified",
                            confidence=float(item.get("importance") or 0.0),
                        )
                    )
            except Exception as exc:
                available["shadow_memory"] = False
                errors.append(f"Shadow Memory lekérdezés sikertelen: {type(exc).__name__}.")

        return evidence[: self.config.evidence_limit], available, errors

    def _status_for(self, attempt: AttemptResult) -> str:
        if attempt.validation.valid:
            return "ok"
        if attempt.classification.intent == "ambiguous":
            return "needs_clarification"
        return "degraded"

    def _build_message(
        self,
        attempt: AttemptResult,
        selected_modules: List[Dict[str, Any]],
        status: str,
        errors: List[str],
    ) -> str:
        classification = attempt.classification
        parts = [f"Megértettem a kérést: „{_shorten(classification.request, 300)}”."]
        parts.append(
            "Osztályozás: "
            f"{INTENT_LABELS_HU.get(classification.intent, classification.intent)}; "
            f"bizonyosság {classification.confidence:.0%}; "
            f"összetettség: {COMPLEXITY_LABELS_HU.get(classification.complexity, classification.complexity)}."
        )
        if classification.uncertainty_reasons:
            parts.append("Bizonytalanság: " + " ".join(classification.uncertainty_reasons))
        if attempt.subtasks:
            parts.append(
                "Részfeladatok: " + " | ".join(f"{item.subtask_id}: {item.action}" for item in attempt.subtasks) + "."
            )
        if attempt.plan:
            parts.append("Végrehajtási terv:")
            for index, step in enumerate(attempt.plan, start=1):
                deps = f" (függőségek: {', '.join(step.dependencies)})" if step.dependencies else ""
                parts.append(f"{index}. {step.hu_text}{deps}")
        if selected_modules:
            parts.append(
                "Modulválasztás: "
                + " → ".join(f"{item.get('display_name', item.get('module'))} (`{item.get('module')}`)" for item in selected_modules)
                + "."
            )
        if attempt.evidence:
            parts.append("Kontextus a tényleges rekordokból:")
            for item in attempt.evidence:
                parts.append(f"- [{item.source}] {item.title}: {item.snippet}")
        else:
            parts.append("Kontextus: nem találtak releváns rekordot a Knowledge Vaultban vagy a Shadow Memoryben.")
        if errors:
            parts.append("Megjegyzés: " + " ".join(errors))
        if status == "needs_clarification":
            questions = attempt.validation.clarification_questions or ["Kérlek, pontosítsd a célt és a várt kimenet."]
            parts.append("Kérem, pontosítsd: " + " ".join(questions))
        elif status == "degraded":
            parts.append("Az elemzés limitált; a fenti bizonytalanságokat érdemes ellenőrizni.")
        else:
            parts.append(
                "A végrehajtás a kiválasztott modulon keresztül fog megtörténni; az ORACLE most tervet, "
                "kontextusállapot és ellenőrzési lépést adott."
            )
        if attempt.attempt > 1:
            parts.append(f"Ez az {attempt.attempt}. elemzési kísérlet volt a korábbi hiányosságok miatt.")
        parts.append("A döntési folyamat naplózva lett.")
        return "\n".join(parts)

    def _limitations(self) -> List[str]:
        return [
            "Nincs beépített generatív nyelvi modell; az osztályozás explicit kulcsszó- és jelzőalapú.",
            "A webes kutatás csak a Web Hunter meghívásakor történik; az ORACLE nem tölt le oldalakat.",
            "A kód-végrehajtás és patch-alkalmazás a Code Intelligence korlátain belül marad.",
            "A Shadow Memory csak jóváhagyott, adatvédelmi szűrésten át elérhető memóriából olvas.",
        ]

    def _not_implemented(self) -> List[str]:
        return [
            "automatikus kódvégrehajtás és patch-alkalmazás",
            "önálló tanulás / automatikus fejlesztés",
            "hálózati kutatás az ORACLE folyamatában",
            "fejlett nyelvmodell-alapú szövegszintézis",
        ]

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        if self._event_bus is not None:
            try:
                self._event_bus.publish(topic, payload, source="oracle_engine")
            except Exception:
                pass

    def _log(self, level: str, message: str, **context: Any) -> None:
        if self._logger is None:
            return
        try:
            if level.upper() == "ERROR":
                self._logger.error("oracle_engine", message, **context)
            else:
                self._logger.info("oracle_engine", message, **context)
        except Exception:
            pass