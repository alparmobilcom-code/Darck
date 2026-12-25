"""
DARCK NEURAL CORE — Shadow Memory Neural Core Module Adapter (Phase 06)
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth

from .models import MemoryConfig, load_memory_config
from .service import ShadowMemoryService


class ShadowMemoryModule(BaseModule):
    """Managed Phase 06 module wrapping the persistent ShadowMemoryService."""

    def __init__(
        self,
        config: Optional[MemoryConfig] = None,
        service: Optional[ShadowMemoryService] = None,
    ) -> None:
        super().__init__(
            ModuleDescriptor(
                name="shadow_memory",
                display_name="Shadow Memory",
                category="memory",
                description="User-approved SQLite memory store with privacy screening and DARCKCHAT GPT retrieval.",
                phase="06",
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
    def service(self) -> Optional[ShadowMemoryService]:
        return self._service

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_memory_config(base_dir=self.context.config.base_dir)
            self._service = ShadowMemoryService(
                config=cfg,
                event_bus=self.context.event_bus,
                logger=self.context.logger,
            )
            self._owns_service = True
        self._active = True
        self._service._emit(
            "memory.module.started",
            {
                "schema_version": self._service.store.schema_version,
                "fts_enabled": self._service.store.fts_enabled,
                "retrieval_interface": "darckchat_gpt_context_v1",
            },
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
            message=(
                f"{st['total_items']} memories · {st['retrievable_items']} retrievable · "
                f"{st['quarantined_items']} quarantined · schema v{st['schema_version']}"
            ),
            details=st,
        )

    def status_details(self) -> Dict[str, Any]:
        return self._service.status() if self._service is not None else {}
