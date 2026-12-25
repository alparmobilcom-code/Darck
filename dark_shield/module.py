"""
DARCK NEURAL CORE — Dark Shield Neural Core Module Adapter (Phase 09)
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth

from .models import DarkShieldConfig, load_shield_config
from .service import DarkShieldService


class DarkShieldModule(BaseModule):
    """Managed Phase 09 module wrapping DarkShieldService."""

    def __init__(
        self,
        config: Optional[DarkShieldConfig] = None,
        service: Optional[DarkShieldService] = None,
    ) -> None:
        super().__init__(
            ModuleDescriptor(
                name="dark_shield",
                display_name="Dark Shield",
                category="defense",
                description="Runtime security protection, API authentication, path traversal guard, and audit logging.",
                phase="09",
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
    def service(self) -> Optional[DarkShieldService]:
        return self._service

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_shield_config(base_dir=self.context.config.base_dir)
            self._service = DarkShieldService(
                config=cfg,
                event_bus=self.context.event_bus,
                logger=self.context.logger,
            )
            self._owns_service = True
        self._active = True
        self._service.log_security_event(
            event_type="module_started",
            severity="info",
            summary="Dark Shield security protection subsystem started",
            details={"phase": "09"},
        )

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
            message=f"Posture: {st['posture_score']}% ({st['posture_status']}) · {st['active_policies']} policies active",
            details=st,
        )

    def status_details(self) -> Dict[str, Any]:
        return self._service.status() if self._service is not None else {}
