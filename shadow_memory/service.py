"""
DARCK NEURAL CORE — Shadow Memory Service & DARCKCHAT GPT Retrieval Interface (Phase 06)
Public API for user-approved persistent memory, project memory, conversation summaries,
contextual retrieval, privacy screening, and audit/export/backup.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from core.event_bus import EventBus
from core.logging_system import StructuredLogger

from .models import (
    Approval,
    MemoryConfig,
    MemoryItem,
    PrivacyScreening,
    compute_expiration,
    load_memory_config,
    utc_now_iso,
)
from .privacy import (
    PrivacyDecision,
    SecretDetectedError,
    SensitivePiIDetectedError,
    screen_fields,
)
from .store import DuplicateMemoryError, ShadowMemoryStore

_RETRIEVAL_DISCLAIMER = (
    "Context assembled solely from user-approved, privacy-screened memories. "
    "Unapproved, quarantined, expired, secret-bearing and unacknowledged-PII records are excluded. "
    "Memory content is contextual recollection, not automatically verified fact."
)


class ShadowMemoryService:
    """Module-facing memory API with strict approval and privacy enforcement."""

    def __init__(
        self,
        config: Optional[MemoryConfig] = None,
        store: Optional[ShadowMemoryStore] = None,
        event_bus: Optional[EventBus] = None,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.config = config if config is not None else load_memory_config()
        self.config.validate()
        self.event_bus = event_bus
        self.logger = logger
        self.store = store if store is not None else ShadowMemoryStore(
            db_path=self.config.resolved_db_path(),
            backup_dir=self.config.resolved_backup_dir(),
            auto_backup_before_migration=self.config.auto_backup_before_migration,
            on_backup=self._on_backup,
            on_migration=self._on_migration,
        )
        self._owns_store = store is None

    def _log(self, level: str, message: str, error: Optional[BaseException] = None, **ctx: Any) -> None:
        if self.logger is not None:
            self.logger.log(level, "shadow_memory", message, context=ctx, error=error)

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        if self.event_bus is not None:
            self.event_bus.publish(topic, payload, source="shadow_memory")

    def _on_backup(self, path: Path) -> None:
        self._log("INFO", "Pre-upgrade memory database backup created", backup_path=str(path))
        self._emit("memory.backup.created", {"path": str(path), "reason": "pre_migration"})

    def _on_migration(self, version: int, name: str) -> None:
        self._log("INFO", f"Applied memory migration v{version}: {name}", version=version, name=name)
        self._emit("memory.migration.applied", {"version": version, "name": name})

    def _screen(
        self,
        fields: Dict[str, Any],
        allow_sensitive_pii: bool = False,
        pii_acknowledgment_note: str = "",
    ) -> PrivacyScreening:
        """Hard privacy gate; secrets are always blocked, PII requires explicit acknowledgment."""
        result = screen_fields({k: str(v) for k, v in fields.items() if v is not None})
        audit = PrivacyDecision(
            result=result,
            allow_sensitive_pii=allow_sensitive_pii,
            pii_acknowledgment_note=pii_acknowledgment_note,
        ).enforce()
        return PrivacyScreening.from_dict(audit)

    # ------------------------------------------------------------------
    # Creating memories & conversation summaries
    # ------------------------------------------------------------------

    def create_memory(
        self,
        title: str,
        content: str,
        approval: Dict[str, Any] | Approval,
        scope: str = "user",
        project: Optional[str] = None,
        session_id: Optional[str] = None,
        category: str = "note",
        tags: Optional[Sequence[str] | str] = None,
        importance: float = 0.50,
        pinned: bool = False,
        retention_policy: str = "ttl",
        ttl_days: Optional[int] = None,
        expires_at: Optional[str] = None,
        source: str = "user",
        conversation_turn_count: Optional[int] = None,
        allow_sensitive_pii: bool = False,
        pii_acknowledgment_note: str = "",
    ) -> Dict[str, Any]:
        """Store a memory only with explicit user approval and passing privacy screening."""
        appr = Approval.from_dict(approval)
        appr.validate()

        fields = {
            "title": title,
            "content": content,
            "category": category,
            "tags": ", ".join(tags) if isinstance(tags, (list, tuple)) else (tags or ""),
            "project": project,
            "session_id": session_id,
            "source": source,
            "approval_note": appr.note,
        }
        privacy = self._screen(fields, allow_sensitive_pii, pii_acknowledgment_note)
        now = utc_now_iso()
        expires_at = expires_at if expires_at is not None else compute_expiration(
            retention_policy, ttl_days, self.config.default_ttl_days, created_at=now
        )
        item = MemoryItem(
            title=str(title or ""),
            content=str(content or ""),
            approval=appr,
            scope=scope,
            project=project,
            session_id=session_id,
            category=category,
            tags=list(tags) if tags is not None else [],
            importance=float(importance),
            pinned=bool(pinned),
            retention_policy=retention_policy,
            ttl_days=ttl_days,
            expires_at=expires_at,
            source=source,
            conversation_turn_count=conversation_turn_count,
            privacy=privacy,
            created_at=now,
            updated_at=now,
        )
        item.validate()

        with self._lock:
            similar = self.store.find_duplicates(title=item.title, content=item.content)
            stored, created = self.store.create_memory(item)
            result = {
                "ok": True,
                "created": created,
                "duplicate": not created,
                "memory": stored.to_dict(include_relations=True),
                "privacy_screening": privacy.to_dict(),
                "similar_duplicates": similar if stored.memory_id not in {m["memory_id"] for m in similar} else
                [m for m in similar if m["memory_id"] != stored.memory_id],
            }
            if not created:
                result["message"] = f"Exact duplicate of memory #{stored.memory_id}; existing record returned."
            self._emit(
                "memory.created" if created else "memory.duplicate",
                {
                    "memory_id": stored.memory_id,
                    "scope": stored.scope,
                    "category": stored.category,
                    "importance": stored.importance,
                    "approved_by": stored.approval.approved_by,
                    "pii_acknowledged": privacy.sensitive_pii_detected,
                },
            )
            self._log(
                "INFO", "Memory created" if created else "Duplicate memory submission detected",
                memory_id=stored.memory_id, scope=stored.scope,
            )
            return result

    def create_project_memory(self, project: str, title: str, content: str, approval: Dict[str, Any] | Approval, **kwargs: Any) -> Dict[str, Any]:
        kwargs.pop("scope", None)
        kwargs["project"] = project
        kwargs.setdefault("category", "project")
        kwargs.setdefault("source", "project_context")
        return self.create_memory(title=title, content=content, approval=approval, scope="project", **kwargs)

    def summarize_conversation(
        self,
        summary: str,
        session_id: str,
        approval: Dict[str, Any] | Approval,
        title: Optional[str] = None,
        project: Optional[str] = None,
        turn_count: Optional[int] = None,
        importance: float = 0.55,
        tags: Optional[Sequence[str]] = None,
        retention_policy: str = "ttl",
        ttl_days: Optional[int] = None,
        allow_sensitive_pii: bool = False,
        pii_acknowledgment_note: str = "",
    ) -> Dict[str, Any]:
        """Create a user-approved conversation summary memory."""
        return self.create_memory(
            title=title or f"Conversation summary · {session_id}",
            content=summary,
            approval=approval,
            scope="conversation",
            category="conversation_summary",
            project=project,
            session_id=session_id,
            conversation_turn_count=turn_count,
            importance=importance,
            tags=tags or ["conversation_summary", session_id[:40]],
            retention_policy=retention_policy,
            ttl_days=ttl_days,
            source="darckchat_gpt",
            allow_sensitive_pii=allow_sensitive_pii,
            pii_acknowledgment_note=pii_acknowledgment_note,
        )

    # ------------------------------------------------------------------
    # Reading, editing, deletion, approval & expiration
    # ------------------------------------------------------------------

    def get_memory(self, memory_id: int, include_history: bool = False) -> Optional[Dict[str, Any]]:
        with self._lock:
            item = self.store.get_memory(memory_id, include_relations=True, include_history=include_history)
            return item.to_dict(include_relations=True, include_history=include_history) if item else None

    def list_memories(
        self,
        scope: Optional[str] = None,
        category: Optional[str] = None,
        project: Optional[str] = None,
        session_id: Optional[str] = None,
        tag: Optional[str] = None,
        min_importance: Optional[float] = None,
        only_retrievable: bool = False,
        include_expired: Optional[bool] = None,
        search: Optional[str] = None,
        limit: int = 120,
        offset: int = 0,
    ) -> Dict[str, Any]:
        with self._lock:
            items = self.store.list_memories(
                scope=scope, category=category, project=project, session_id=session_id,
                tag=tag, min_importance=min_importance, only_retrievable=only_retrievable,
                include_expired=include_expired, search=search, limit=limit, offset=offset,
            )
            return {
                "ok": True,
                "items": [i.to_dict(include_relations=False) for i in items],
                "stats": self.store.stats(),
                "categories": self.store.categories(),
                "projects": self.store.projects(),
                "tags": self.store.tags(),
                "policy": _RETRIEVAL_DISCLAIMER,
            }

    def search_memories(
        self,
        query: str,
        scope: Optional[str] = None,
        category: Optional[str] = None,
        project: Optional[str] = None,
        session_id: Optional[str] = None,
        tag: Optional[str] = None,
        min_importance: Optional[float] = None,
        only_retrievable: bool = False,
        include_expired: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        exp = (not only_retrievable) if include_expired is None else include_expired
        with self._lock:
            items, mode = self.store.search_memories(
                query,
                scope=scope, category=category, project=project, session_id=session_id,
                tag=tag, min_importance=min_importance, only_retrievable=only_retrievable,
                include_expired=exp, limit=limit,
            )
            return {
                "ok": True,
                "query": query,
                "search_mode": mode,
                "items": [i.to_dict(include_relations=False) for i in items[offset:offset + limit]],
            }

    def update_memory(
        self,
        memory_id: int,
        actor: str = "user",
        allow_sensitive_pii: bool = False,
        pii_acknowledgment_note: str = "",
        **changes: Any,
    ) -> Dict[str, Any]:
        with self._lock:
            current = self.store.get_memory(memory_id, include_relations=False)
            if current is None:
                return {"ok": False, "error": f"Memory #{memory_id} not found."}
            text_keys = [k for k in changes if k in ("title", "content", "category", "tags", "project", "session_id", "source")]
            if text_keys:
                fields = {
                    k: (", ".join(changes[k]) if k == "tags" and isinstance(changes[k], (list, tuple)) else changes[k])
                    for k in text_keys
                }
                try:
                    self._screen(fields, allow_sensitive_pii, pii_acknowledgment_note)
                except (SecretDetectedError, SensitivePiIDetectedError) as exc:
                    return {
                        "ok": False,
                        "error": str(exc),
                        "privacy_screening": exc.result.to_dict(),
                        "conflict": "privacy",
                    }
            try:
                updated = self.store.update_memory(memory_id, actor=actor, **changes)
            except DuplicateMemoryError as exc:
                return {"ok": False, "error": str(exc), "conflict": "duplicate"}
            if updated is None:
                return {"ok": False, "error": f"Memory #{memory_id} not found."}
            self._emit("memory.updated", {"memory_id": memory_id, "revision": updated.revision})
            return {"ok": True, "memory": updated.to_dict(include_relations=True)}

    def delete_memory(self, memory_id: int, actor: str = "user") -> Dict[str, Any]:
        with self._lock:
            deleted = self.store.delete_memory(memory_id, actor=actor)
            if deleted:
                self._emit("memory.deleted", {"memory_id": memory_id, "actor": actor})
            return {"ok": deleted, "memory_id": memory_id}

    def approve_memory(
        self,
        memory_id: int,
        approved_by: str,
        note: str = "",
        allow_sensitive_pii: bool = False,
        pii_acknowledgment_note: str = "",
    ) -> Dict[str, Any]:
        """Explicitly approve a legacy/quarantined memory after full privacy screening."""
        appr = Approval(approved_by=approved_by, approved=True, note=note)
        appr.validate()
        with self._lock:
            current = self.store.get_memory(memory_id, include_relations=False)
            if current is None:
                return {"ok": False, "error": f"Memory #{memory_id} not found."}
            privacy = self._screen(
                {
                    "title": current.title,
                    "content": current.content,
                    "project": current.project,
                    "session_id": current.session_id,
                    "approval_note": note,
                },
                allow_sensitive_pii,
                pii_acknowledgment_note,
            )
            updated = self.store.update_memory(
                memory_id, actor=approved_by, approval=appr, privacy=privacy, quarantined=False
            )
            self._emit("memory.approved", {"memory_id": memory_id, "approved_by": approved_by})
            return {"ok": True, "memory": updated.to_dict(include_relations=True)}

    def pin_memory(self, memory_id: int, pinned: bool = True, actor: str = "user") -> Dict[str, Any]:
        return self.update_memory(memory_id, actor=actor, pinned=bool(pinned))

    def set_expiration(
        self,
        memory_id: int,
        retention_policy: Optional[str] = None,
        ttl_days: Optional[int] = None,
        expires_at: Optional[str] = None,
        actor: str = "user",
        clear_expiration: bool = False,
    ) -> Dict[str, Any]:
        with self._lock:
            current = self.store.get_memory(memory_id, include_relations=False)
            if current is None:
                return {"ok": False, "error": f"Memory #{memory_id} not found."}
            policy = retention_policy or current.retention_policy
            days = current.ttl_days if ttl_days is None else ttl_days
            changes: Dict[str, Any] = {"retention_policy": policy, "ttl_days": days}
            if clear_expiration:
                changes["expires_at"] = None
                changes["retention_policy"] = "permanent"
            elif expires_at is not None:
                changes["expires_at"] = expires_at
            else:
                changes["expires_at"] = compute_expiration(
                    policy, days, self.config.default_ttl_days, created_at=current.created_at
                )
            return self.update_memory(memory_id, actor=actor, **changes)

    # ------------------------------------------------------------------
    # DARCKCHAT GPT contextual retrieval interface
    # ------------------------------------------------------------------

    def retrieve_for_darckchat_gpt(
        self,
        query: str = "",
        scope: Optional[str] = None,
        project: Optional[str] = None,
        session_id: Optional[str] = None,
        category: Optional[str] = None,
        tag: Optional[str] = None,
        min_importance: Optional[float] = None,
        include_expired: bool = False,
        include_related: bool = True,
        limit: Optional[int] = None,
        record_access: bool = True,
    ) -> Dict[str, Any]:
        """
        Official retrieval interface providing relevant, safe memories to DARCKCHAT GPT.
        Returns both structured records and a ready-to-inject context_text with explicit labels.
        """
        max_items = self.config.max_retrieval_items if limit is None else int(limit)
        max_items = max(1, min(max_items, 30))
        with self._lock:
            ranked = self.store.retrieve_context(
                query=query,
                scope=scope,
                project=project,
                session_id=session_id,
                category=category,
                tag=tag,
                min_importance=min_importance,
                include_expired=include_expired,
                limit=min(max_items, self.config.max_retrieval_items),
                include_related=include_related,
                related_limit=self.config.related_expansion_limit,
                record_access=record_access,
            )
            stats = self.store.stats()

        safe_entries = []
        for entry in ranked:
            mem = entry["memory"]
            item = self.store.get_memory(mem["id"], include_relations=False)
            if item is None or not self.store.is_retrievable(item, include_expired=include_expired):
                continue  # belt-and-suspenders privacy gate
            safe_entries.append({
                "memory_id": mem["id"],
                "title": mem["title"],
                "content": mem["content"],
                "scope": mem["scope"],
                "category": mem["category"],
                "project": mem["project"],
                "session_id": mem["session_id"],
                "tags": mem["tags"],
                "importance": mem["importance"],
                "effective_importance": mem["effective_importance"],
                "importance_label": mem["importance_label"],
                "pinned": mem["pinned"],
                "expires_at": mem["expires_at"],
                "approved_by": mem["approval"]["approved_by"],
                "pii_acknowledged": mem["privacy"]["sensitive_pii_detected"],
                "relevance_score": entry["relevance_score"],
                "retrieval_reason": entry["retrieval_reason"],
            })

        lines = ["# Approved Shadow Memory Context (DARCKCHAT GPT)"]
        for e in safe_entries:
            pii_tag = " · [SENSITIVE PII — USER ACKNOWLEDGED]" if e["pii_acknowledged"] else ""
            lines.append(
                f"- [SM-{e['memory_id']} | {e['scope'].upper()} | {e['category']} | "
                f"importance {e['effective_importance']:.2f} ({e['importance_label']}){pii_tag}] "
                f"{e['title']}: {e['content']}"
            )
        context_text = "\n".join(lines)
        return {
            "ok": True,
            "interface": "darckchat_gpt_context_v1",
            "query": query,
            "limit": max_items,
            "filters": {
                "scope": scope, "project": project, "session_id": session_id,
                "category": category, "tag": tag, "include_expired": include_expired,
            },
            "privacy_policy": "Only user-approved, privacy-screened, non-expired memories are returned.",
            "exclusions": {
                "unapproved_or_quarantined": stats["quarantined_items"],
                "expired": stats["expired_items"],
                "secrets": 0,
            },
            "count": len(safe_entries),
            "memories": safe_entries,
            "context_text": context_text,
            "disclaimer": _RETRIEVAL_DISCLAIMER,
        }

    # Aliases for other DARCK NEURAL CORE modules
    retrieve_context = retrieve_for_darckchat_gpt
    get_context = retrieve_for_darckchat_gpt

    # ------------------------------------------------------------------
    # Relationships, history, duplicates, privacy audit
    # ------------------------------------------------------------------

    def add_relationship(
        self, source_id: int, target_id: int, relation_type: str = "relates_to", note: str = ""
    ) -> Dict[str, Any]:
        with self._lock:
            try:
                rel = self.store.add_relationship(source_id, target_id, relation_type, note)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            self._emit("memory.relationship.created", rel)
            return {"ok": True, "relationship": rel}

    def remove_relationship(self, memory_id: int, relationship_id: int) -> Dict[str, Any]:
        with self._lock:
            ok = self.store.delete_relationship(memory_id, relationship_id)
            if ok:
                self._emit("memory.relationship.deleted", {"memory_id": memory_id, "relationship_id": relationship_id})
            return {"ok": ok}

    def get_relationships(self, memory_id: int) -> Dict[str, Any]:
        with self._lock:
            return {"ok": True, "items": self.store.list_relationships(memory_id)}

    def get_related_memories(self, memory_id: int, limit: int = 6, min_similarity: float = 0.12) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "items": self.store.find_related(memory_id, limit=limit, min_similarity=min_similarity),
            }

    def get_history(self, memory_id: Optional[int] = None, limit: int = 50) -> Dict[str, Any]:
        with self._lock:
            return {"ok": True, "items": self.store.list_history(memory_id=memory_id, limit=limit)}

    def detect_duplicates(self, title: Optional[str] = None, content: Optional[str] = None,
                          memory_id: Optional[int] = None, min_similarity: Optional[float] = None) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "matches": self.store.find_duplicates(
                    title=title, content=content, memory_id=memory_id,
                    min_similarity=0.85 if min_similarity is None else float(min_similarity),
                ),
            }

    def privacy_audit(self) -> Dict[str, Any]:
        with self._lock:
            return self.store.privacy_audit()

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
        self._emit("memory.backup.created", {"path": str(path), "reason": "manual"})
        self._log("INFO", "Shadow Memory backup created", backup_path=str(path))
        return path

    def status(self) -> Dict[str, Any]:
        return {
            "phase": "06",
            "module": "shadow_memory",
            "operational": True,
            "approval_required": True,
            "secrets_never_stored": True,
            "pii_never_silent": True,
            "retrieval_interface": "darckchat_gpt_context_v1",
            "default_ttl_days": self.config.default_ttl_days,
            "stats": self.store.stats(),
            "categories": self.store.categories(),
            "projects": self.store.projects(),
            "db_path": str(self.store.db_path),
            "backup_dir": str(self.store.backup_dir),
        }

    def close(self) -> None:
        if self._owns_store:
            self.store.close()
