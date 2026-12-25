"""
DARCK NEURAL CORE — Knowledge Vault Neural Core Module Adapter (Phase 05)
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth

from .models import VaultConfig, load_vault_config
from .service import KnowledgeVaultService


class KnowledgeVaultModule(BaseModule):
    """Managed Phase 05 module wrapping the persistent KnowledgeVaultService."""

    def __init__(
        self,
        config: Optional[VaultConfig] = None,
        service: Optional[KnowledgeVaultService] = None,
    ) -> None:
        super().__init__(
            ModuleDescriptor(
                name="knowledge_vault",
                display_name="Knowledge Vault",
                category="storage",
                description="Persistent SQLite/FTS5 knowledge repository with provenance, verification & history.",
                phase="05",
                implemented=True,
                dependencies=("structured_logger", "event_bus"),
                critical=False,
            )
        )
        self._config = config
        self._service = service
        self._owns_service = service is None
        self._active = False

    @property
    def service(self) -> Optional[KnowledgeVaultService]:
        return self._service

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_vault_config(base_dir=self.context.config.base_dir)
            self._service = KnowledgeVaultService(
                config=cfg,
                event_bus=self.context.event_bus,
                logger=self.context.logger,
            )
            self._owns_service = True
        self._active = True
        self._service._emit(
            "vault.module.started",
            {"schema_version": self._service.store.schema_version, "fts_enabled": self._service.store.fts_enabled},
        )

    def stop(self) -> None:
        self._active = False
        if self._service is not None and self._owns_service:
            self._service.close()
            self._service = None

    def health_check(self) -> ModuleHealth:
        if not self._active or self._service is None:
            return ModuleHealth(healthy=False, message="inactive")
        st = self._service.status()["stats"]
        return ModuleHealth(
            healthy=True,
            message=f"{st['total_items']} items · {st['confirmed_facts']} confirmed · schema v{st['schema_version']}",
            details=st,
        )

    def status_details(self) -> Dict[str, Any]:
        return self._service.status() if self._service is not None else {}
