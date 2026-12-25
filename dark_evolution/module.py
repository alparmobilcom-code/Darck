"""
DARCK NEURAL CORE — Dark Evolution Neural Core Module Adapter (Phase 10)
Integrates the controlled self-improvement proposal service into the ModuleRegistry.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth

from .models import DarkEvolutionConfig, load_evolution_config
from .service import DarkEvolutionService


class DarkEvolutionModule(BaseModule):
    """Managed Phase 10 module wrapping DarkEvolutionService."""

    def __init__(
        self,
        config: Optional[DarkEvolutionConfig] = None,
        service: Optional[DarkEvolutionService] = None,
    ) -> None:
        super().__init__(
            ModuleDescriptor(
                name="dark_evolution",
                display_name="Dark Evolution",
                category="evolution",
                description=(
                    "Controlled self-improvement proposals: own-source analysis, bug/performance/architecture "
                    "findings, backup-first diffs, explicit approval, isolated sandbox tests, comparison, "
                    "user-deployed changes, rollback and a persistent development history."
                ),
                phase="10",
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
    def service(self) -> Optional[DarkEvolutionService]:
        return self._service

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_evolution_config(base_dir=self.context.config.base_dir)
            self._service = DarkEvolutionService(
                config=cfg,
                event_bus=self.context.event_bus,
                logger=self.context.logger,
            )
            self._owns_service = True
        self._active = True
        self._service._emit(
            "dark_evolution.module.started",
            {"phase": "10", "production_auto_modification": False, "explicit_approval_required": True},
        )

    def stop(self) -> None:
        self._active = False
        if self._service is not None and self._owns_service:
            self._service.close()
            self._service = None

    def health_check(self) -> ModuleHealth:
        if not self._active or self._service is None:
            return ModuleHealth(healthy=False, message="inactive")
        st = self._service.storage.stats()
        return ModuleHealth(
            healthy=True,
            message=(
                f"{st['pending_proposals']} pending · {st['passed_proposals']} tests passed · "
                f"{st['deployed_proposals']} deployed · {st['rollbacks']} rollbacks"
            ),
            details=st,
        )

    def status_details(self) -> Dict[str, Any]:
        return self._service.status() if self._service is not None else {}
