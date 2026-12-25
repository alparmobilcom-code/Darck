"""
DARCK NEURAL CORE — Knowledge Vault Service & Inter-Module API (Phase 05)
Public API used by the Flask dashboard and other DARCK NEURAL CORE modules.
Enforces mandatory provenance and never presents unverified entries as confirmed facts.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from core.event_bus import EventBus
from core.logging_system import StructuredLogger

from .models import (
    CONFIRMED_CONFIDENCE_THRESHOLD,
    DEFAULT_CONFIDENCE,
    VALID_VERIFICATION_STATUSES,
    KnowledgeItem,
    OriginType,
    Provenance,
    SourceReference,
    VaultConfig,
    is_confirmed_fact,
    utc_now_iso,
    verification_warning,
)
from .store import DuplicateKnowledgeError, KnowledgeVaultStore


class UnverifiedKnowledgeError(ValueError):
    """Raised when a consumer requests an unverified item as a confirmed fact."""


class KnowledgeVaultService:
    """Module-facing knowledge API backed by persistent SQLite storage."""

    def __init__(
        self,
        config: Optional[VaultConfig] = None,
        store: Optional[KnowledgeVaultStore] = None,
        event_bus: Optional[EventBus] = None,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.config = config if config is not None else VaultConfig()
        self.config.validate()
        self.event_bus = event_bus
        self.logger = logger
        self.store = store if store is not None else KnowledgeVaultStore(
            db_path=self.config.resolved_db_path(),
            backup_dir=self.config.resolved_backup_dir(),
            auto_backup_before_migration=self.config.auto_backup_before_migration,
            duplicate_similarity_threshold=self.config.duplicate_similarity_threshold,
            on_backup=self._on_backup,
            on_migration=self._on_migration,
        )
        self._owns_store = store is None

    def _log(self, level: str, message: str, error: Optional[BaseException] = None, **ctx: Any) -> None:
        if self.logger is not None:
            self.logger.log(level, "knowledge_vault", message, context=ctx, error=error)

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        if self.event_bus is not None:
            self.event_bus.publish(topic, payload, source="knowledge_vault")

    def _on_backup(self, path: Path) -> None:
        self._log("INFO", "Pre-upgrade database backup created", backup_path=str(path))
        self._emit("vault.backup.created", {"path": str(path), "reason": "pre_migration"})

    def _on_migration(self, version: int, name: str) -> None:
        self._log("INFO", f"Applied vault migration v{version}: {name}", version=version, name=name)
        self._emit("vault.migration.applied", {"version": version, "name": name})

    @staticmethod
    def _provenance_from(payload: Dict[str, Any]) -> Provenance:
        prov = payload.get("provenance")
        if isinstance(prov, Provenance):
            return prov
        if not isinstance(prov, dict):
            prov = {}
        merged = {
            "origin_ref": payload.get("origin_ref") or prov.get("origin_ref") or "",
            "origin_type": payload.get("origin_type") or prov.get("origin_type") or OriginType.MANUAL.value,
            "author": payload.get("author") or prov.get("author") or "",
            "method": payload.get("method") or prov.get("method") or "",
            "source_url": payload.get("source_url") or prov.get("source_url"),
            "collected_at": prov.get("collected_at") or utc_now_iso(),
        }
        obj = Provenance.from_dict(merged)
        obj.validate()
        return obj

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def create_knowledge(
        self,
        title: str,
        content: str,
        provenance: Dict[str, Any] | Provenance | str,
        category: str = "general",
        tags: Optional[Sequence[str] | str] = None,
        summary: str = "",
        confidence: float = DEFAULT_CONFIDENCE,
        verification_status: str = "unverified",
        verified_by: Optional[str] = None,
        verification_note: Optional[str] = None,
        created_by: str = "operator",
        sources: Optional[Sequence[Dict[str, Any] | SourceReference]] = None,
        relationships: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Create a knowledge record. Provenance is mandatory; default status is UNVERIFIED."""
        if verification_status not in VALID_VERIFICATION_STATUSES:
            raise ValueError(f"Invalid verification_status '{verification_status}'.")
        if verification_status == "verified" and not str(verified_by or "").strip():
            raise ValueError("Verified records require verified_by for accountability.")
        prov = Provenance.from_dict(provenance)
        prov.validate()
        sources = list(sources or [])
        # Every item carries provenance; source URL in provenance is also a citable source reference.
        if prov.source_url and not any(s.get("url") == prov.source_url for s in sources if isinstance(s, dict)):
            sources.append({"title": prov.origin_ref, "url": prov.source_url, "citation": prov.origin_ref})

        item = KnowledgeItem(
            title=str(title or ""),
            content=str(content or ""),
            provenance=prov,
            category=category,
            tags=list(tags) if tags is not None else [],
            summary=summary,
            confidence=float(confidence),
            verification_status=verification_status,
            verified_at=utc_now_iso() if verification_status in ("verified", "reviewed") else None,
            verified_by=verified_by,
            verification_note=verification_note,
            created_by=created_by,
        )
        item.validate()

        with self._lock:
            similar = self.store.find_duplicates(title=item.title, content=item.content)
            stored, created = self.store.create_item(item, sources=sources)
            added_rels: List[Dict[str, Any]] = []
            if created and stored.item_id is not None and relationships:
                for rel in relationships:
                    try:
                        added_rels.append(
                            self.store.add_relationship(
                                stored.item_id,
                                int(rel["target_id"]),
                                str(rel.get("relation_type", "relates_to")),
                                str(rel.get("note", "")),
                            )
                        )
                    except ValueError:
                        continue
                if added_rels:
                    stored = self.store.get_item(stored.item_id) or stored

            payload = stored.to_dict(include_relations=True)
            warning = verification_warning(stored.verification_status, stored.confidence)
            result = {
                "ok": True,
                "created": created,
                "duplicate": not created,
                "item": payload,
                "is_confirmed_fact": stored.is_confirmed,
                "verification_warning": warning,
                "similar_duplicates": [m for m in similar if m.get("item_id") != stored.item_id],
            }
            if not created:
                result["message"] = f"Exact duplicate of knowledge item #{stored.item_id}; existing record returned."
            self._emit(
                "vault.knowledge.created" if created else "vault.knowledge.duplicate",
                {
                    "item_id": stored.item_id,
                    "title": stored.title,
                    "category": stored.category,
                    "verification_status": stored.verification_status,
                    "is_confirmed_fact": stored.is_confirmed,
                    "duplicate": not created,
                },
            )
            self._log(
                "INFO",
                "Knowledge item created" if created else "Duplicate knowledge submission detected",
                item_id=stored.item_id,
                status=stored.verification_status,
            )
            return result

    def get_knowledge(self, item_id: int, include_history: bool = False) -> Optional[Dict[str, Any]]:
        with self._lock:
            item = self.store.get_item(item_id, include_relations=True, include_history=include_history)
            return item.to_dict(include_relations=True, include_history=include_history) if item else None

    def list_knowledge(
        self,
        category: Optional[str] = None,
        tag: Optional[str] = None,
        verification_status: Optional[str] = None,
        min_confidence: Optional[float] = None,
        only_confirmed: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> Dict[str, Any]:
        with self._lock:
            items = self.store.list_items(
                category=category, tag=tag, verification_status=verification_status,
                min_confidence=min_confidence, only_confirmed=only_confirmed,
                limit=limit, offset=offset,
            )
            return {
                "ok": True,
                "items": [i.to_dict(include_relations=False) for i in items],
                "stats": self.store.stats(),
                "categories": self.store.categories(),
                "tags": self.store.tags(),
                "disclaimer": verification_warning("unverified", DEFAULT_CONFIDENCE),
            }

    def search_knowledge(
        self,
        query: str,
        category: Optional[str] = None,
        tag: Optional[str] = None,
        verification_status: Optional[str] = None,
        min_confidence: Optional[float] = None,
        only_confirmed: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> Dict[str, Any]:
        with self._lock:
            items, mode = self.store.search_items(
                query, category=category, tag=tag, verification_status=verification_status,
                min_confidence=min_confidence, only_confirmed=only_confirmed,
                limit=limit, offset=offset,
            )
            return {
                "ok": True,
                "query": query,
                "search_mode": mode,
                "items": [i.to_dict(include_relations=False) for i in items],
                "stats": self.store.stats(),
            }

    def update_knowledge(self, item_id: int, actor: str = "operator", **changes: Any) -> Dict[str, Any]:
        with self._lock:
            try:
                updated = self.store.update_item(item_id, actor=actor, **changes)
            except DuplicateKnowledgeError as exc:
                return {"ok": False, "error": str(exc), "conflict": "duplicate"}
            if updated is None:
                return {"ok": False, "error": f"Knowledge item #{item_id} not found."}
            self._emit(
                "vault.knowledge.updated",
                {"item_id": item_id, "revision": updated.revision, "status": updated.verification_status},
            )
            return {"ok": True, "item": updated.to_dict(include_relations=True)}

    def delete_knowledge(self, item_id: int, actor: str = "operator") -> Dict[str, Any]:
        with self._lock:
            deleted = self.store.delete_item(item_id, actor=actor)
            if deleted:
                self._emit("vault.knowledge.deleted", {"item_id": item_id, "actor": actor})
            return {"ok": deleted, "item_id": item_id}

    def verify_knowledge(
        self,
        item_id: int,
        status: str,
        confidence: Optional[float] = None,
        verified_by: str = "operator",
        note: str = "",
    ) -> Dict[str, Any]:
        with self._lock:
            item = self.store.set_verification(
                item_id, status=status, confidence=confidence, verified_by=verified_by, note=note
            )
            if item is None:
                return {"ok": False, "error": f"Knowledge item #{item_id} not found."}
            self._emit(
                "vault.knowledge.verified",
                {
                    "item_id": item_id,
                    "status": item.verification_status,
                    "confidence": item.confidence,
                    "is_confirmed_fact": item.is_confirmed,
                },
            )
            return {"ok": True, "item": item.to_dict(include_relations=True)}

    # ------------------------------------------------------------------
    # Sources & relationships
    # ------------------------------------------------------------------

    def add_source(self, item_id: int, source: Dict[str, Any] | SourceReference) -> Dict[str, Any]:
        with self._lock:
            src = self.store.add_source(item_id, source)
            return {"ok": src is not None, "source": src.to_dict() if src else None}

    def remove_source(self, item_id: int, source_id: int) -> Dict[str, Any]:
        with self._lock:
            return {"ok": self.store.delete_source(item_id, source_id)}

    def add_relationship(
        self, source_id: int, target_id: int, relation_type: str = "relates_to", note: str = ""
    ) -> Dict[str, Any]:
        with self._lock:
            try:
                rel = self.store.add_relationship(source_id, target_id, relation_type, note)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            self._emit("vault.relationship.created", rel)
            return {"ok": True, "relationship": rel}

    def remove_relationship(self, item_id: int, relationship_id: int) -> Dict[str, Any]:
        with self._lock:
            ok = self.store.delete_relationship(item_id, relationship_id)
            if ok:
                self._emit("vault.relationship.deleted", {"item_id": item_id, "relationship_id": relationship_id})
            return {"ok": ok}

    def get_relationships(self, item_id: int) -> Dict[str, Any]:
        with self._lock:
            return {"ok": True, "items": self.store.list_relationships(item_id)}

    def get_history(self, item_id: Optional[int] = None, limit: int = 50) -> Dict[str, Any]:
        with self._lock:
            return {"ok": True, "items": self.store.list_history(knowledge_id=item_id, limit=limit)}

    def detect_duplicates(
        self,
        title: Optional[str] = None,
        content: Optional[str] = None,
        item_id: Optional[int] = None,
        min_similarity: Optional[float] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            matches = self.store.find_duplicates(
                title=title, content=content, item_id=item_id, min_similarity=min_similarity
            )
            return {
                "ok": True,
                "threshold": min_similarity if min_similarity is not None else self.store.duplicate_similarity_threshold,
                "matches": matches,
            }

    # ------------------------------------------------------------------
    # Epistemic safety API for other modules
    # ------------------------------------------------------------------

    def get_confirmed_facts(self, category: Optional[str] = None, limit: int = 100) -> Dict[str, Any]:
        """Return ONLY verified records meeting the confirmed confidence threshold."""
        with self._lock:
            items = self.store.list_items(
                category=category, only_confirmed=True, limit=limit
            )
            return {
                "ok": True,
                "confirmed_facts": [i.to_dict(include_relations=False) for i in items],
                "threshold": CONFIRMED_CONFIDENCE_THRESHOLD,
            }

    def require_confirmed_fact(self, item_id: int) -> Dict[str, Any]:
        """Raise UnverifiedKnowledgeError unless the item is explicitly verified."""
        item = self.store.get_item(item_id, include_relations=False)
        if item is None:
            raise KeyError(f"Knowledge item #{item_id} does not exist.")
        warning = verification_warning(item.verification_status, item.confidence)
        if warning or not is_confirmed_fact(item.verification_status, item.confidence):
            raise UnverifiedKnowledgeError(
                f"Knowledge item #{item_id} is NOT a confirmed fact ({item.verification_status}, confidence {item.confidence:.2f})."
            )
        return item.to_dict(include_relations=True)

    def format_statement(self, item_id: int) -> str:
        """Return a statement that always labels unverified content explicitly."""
        item = self.store.get_item(item_id, include_relations=False)
        if item is None:
            raise KeyError(f"Knowledge item #{item_id} does not exist.")
        if item.is_confirmed:
            return f"[VERIFIED · confidence {item.confidence:.2f}] {item.title}: {item.content}"
        return (
            f"[NOT CONFIRMED · {item.verification_status.upper()} · confidence {item.confidence:.2f}] "
            f"{item.title}: {item.content}"
        )

    def ingest_reader_document(self, document: Dict[str, Any], actor: str = "deep_reader") -> Dict[str, Any]:
        """
        Inter-module API: ingest an AnalyzedDocument from Deep Reader as unverified
        knowledge items with full provenance and source references.
        """
        doc_id = document.get("doc_id")
        source_ref = str(document.get("source_ref") or f"reader:doc:{doc_id}")
        source_url = document.get("source_url")
        created_items: List[Dict[str, Any]] = []
        with self._lock:
            facts = document.get("facts") or []
            candidates: List[Dict[str, Any]] = [
                {
                    "title": str(document.get("title") or source_ref),
                    "content": str(document.get("summary") or document.get("excerpt") or ""),
                    "category": str(document.get("classification") or "docs"),
                    "tags": list(document.get("keywords") or [])[:15],
                    "summary": str(document.get("summary") or "")[:2000],
                }
            ]
            for idx, fact in enumerate(facts):
                statement = str(fact.get("statement") or "").strip()
                if statement:
                    candidates.append({
                        "title": f"{document.get('title') or 'Document'} — fact #{idx + 1}",
                        "content": statement,
                        "category": str(document.get("classification") or "docs"),
                        "tags": list(document.get("topics") or [])[:8],
                        "summary": "",
                        "fact_source_ref": str(fact.get("source_ref") or source_ref),
                        "locator": " · ".join(
                            str(x) for x in (fact.get("section_label"), fact.get("page_number")) if x
                        ),
                    })
            for entry in candidates:
                if not entry["content"].strip():
                    continue
                ref = entry.pop("fact_source_ref", source_ref)
                locator = entry.pop("locator", "")
                sources = [{"title": source_ref, "url": source_url, "citation": ref, "locator": locator}]
                res = self.create_knowledge(
                    **entry,
                    provenance={
                        "origin_type": "deep_reader",
                        "origin_ref": ref,
                        "author": str(document.get("summary_provider") or "deep_reader"),
                        "method": "reader.document_ingest",
                        "source_url": source_url,
                    },
                    confidence=0.5,
                    verification_status="unverified",
                    created_by=actor,
                    sources=sources,
                )
                created_items.append(res["item"])
        return {
            "ok": True,
            "source_doc_id": doc_id,
            "source_ref": source_ref,
            "items": created_items,
            "created_count": sum(1 for x in created_items if x.get("revision") == 1),
            "warning": verification_warning("unverified", 0.5),
        }

    # ------------------------------------------------------------------
    # Export, backup & status
    # ------------------------------------------------------------------

    def export(self, format: str = "json", include_history: bool = True) -> Dict[str, Any]:
        fmt = format.lower()
        if fmt == "json":
            return {"ok": True, "format": "json", "data": self.store.export_data(include_history=include_history)}
        if fmt == "markdown":
            return {"ok": True, "format": "markdown", "markdown": self.store.export_markdown()}
        if fmt == "backup":
            path = self.backup()
            return {"ok": True, "format": "backup", "path": str(path), "backup_count": self.store.stats()["backup_count"]}
        raise ValueError("Export format must be one of: json, markdown, backup.")

    def backup(self) -> Path:
        path = self.store.backup()
        self._emit("vault.backup.created", {"path": str(path), "reason": "manual"})
        self._log("INFO", "Knowledge Vault backup created", backup_path=str(path))
        return path

    def status(self) -> Dict[str, Any]:
        return {
            "phase": "05",
            "module": "knowledge_vault",
            "operational": True,
            "provenance_required": True,
            "confirmed_fact_threshold": CONFIRMED_CONFIDENCE_THRESHOLD,
            "epistemic_policy": "Unverified records are never presented as confirmed facts.",
            "stats": self.store.stats(),
            "categories": self.store.categories(),
            "tags": self.store.tags(),
            "db_path": str(self.store.db_path),
            "backup_dir": str(self.store.backup_dir),
        }

    def close(self) -> None:
        if self._owns_store:
            self.store.close()
