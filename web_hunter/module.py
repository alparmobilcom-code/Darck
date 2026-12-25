"""
DARCK NEURAL CORE — Web Hunter Neural Core Module Adapter (Phase 03)
Integrates WebHunterService into the central ModuleRegistry lifecycle.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth

from .models import HunterConfig, load_hunter_config
from .service import WebHunterService


class WebHunterModule(BaseModule):
    """Managed Phase 03 module wrapping WebHunterService."""

    def __init__(
        self,
        config: Optional[HunterConfig] = None,
        service: Optional[WebHunterService] = None,
    ) -> None:
        super().__init__(
            ModuleDescriptor(
                name="web_hunter",
                display_name="Web Hunter",
                category="acquisition",
                description="Modular public-source discovery engine respecting robots.txt and rate limits.",
                phase="03",
                implemented=True,
                dependencies=("structured_logger", "event_bus", "task_scheduler"),
                critical=False,
            )
        )
        self._config = config
        self._service: Optional[WebHunterService] = service
        self._owns_service: bool = service is None
        self._active = False

    @property
    def service(self) -> Optional[WebHunterService]:
        return self._service

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_hunter_config(base_dir=self.context.config.base_dir)
            self._service = WebHunterService(
                config=cfg,
                event_bus=self.context.event_bus,
                logger=self.context.logger,
            )
            self._owns_service = True
        self._active = True

    def stop(self) -> None:
        self._active = False
        if self._service is not None and self._owns_service:
            self._service.close()
            self._service = None

    def health_check(self) -> ModuleHealth:
        if not self._active or self._service is None:
            return ModuleHealth(healthy=False, message="inactive")
        st = self._service.status()
        return ModuleHealth(
            healthy=True,
            message=f"provider: {st['active_provider']} · {st['stats']['discovered_sources']} sources",
            details=st["stats"],
        )

    def status_details(self) -> Dict[str, Any]:
        if self._service is None:
            return {}
        return self._service.status()
