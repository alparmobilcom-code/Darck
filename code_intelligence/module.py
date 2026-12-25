"""
DARCK NEURAL CORE — Code Intelligence Neural Core Module Adapter (Phase 08)
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth

from .models import CodeIntelligenceConfig, load_code_config
from .service import CodeIntelligenceService


class CodeIntelligenceModule(BaseModule):
    """Managed Phase 08 module wrapping CodeIntelligenceService."""

    def __init__(
        self,
        config: Optional[CodeIntelligenceConfig] = None,
        service: Optional[CodeIntelligenceService] = None,
    ) -> None:
        super().__init__(
            ModuleDescriptor(
                name="code_intelligence",
                display_name="Code Intelligence",
                category="cognition",
                description="Safe static analysis, syntax checking, backup-first change governance & DARK EVOLUTION feed.",
                phase="08",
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
    def service(self) -> Optional[CodeIntelligenceService]:
        return self._service

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_code_config(base_dir=self.context.config.base_dir)
            self._service = CodeIntelligenceService(
                config=cfg,
                event_bus=self.context.event_bus,
                logger=self.context.logger,
            )
            self._owns_service = True
        self._active = True
        self._service._emit(
            "code_intelligence.module.started",
            {"phase": "08", "auto_execution": False},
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
            message=f"{st['pending_proposals']} pending · {st['applied_proposals']} applied · {st['change_reports']} reports",
            details=st,
        )

    def status_details(self) -> Dict[str, Any]:
        return self._service.status() if self._service is not None else {}
