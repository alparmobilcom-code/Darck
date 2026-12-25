"""
DARCK NEURAL CORE — Auto Learn Neural Core Module Adapter (Phase 07)
Integrates the controlled public-information learning scheduler into the ModuleRegistry.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth

from .models import LearningConfig, load_learning_config
from .service import AutoLearnService


class AutoLearnModule(BaseModule):
    """Managed Phase 07 module wrapping AutoLearnService."""

    def __init__(
        self,
        config: Optional[LearningConfig] = None,
        service: Optional[AutoLearnService] = None,
        dependencies: Optional[Dict[str, Any] | Callable[[], Dict[str, Any]]] = None,
    ) -> None:
        super().__init__(
            ModuleDescriptor(
                name="auto_learn",
                display_name="Auto Learn",
                category="learning",
                description="User-controlled public-source research scheduler with quality, privacy and resource limits.",
                phase="07",
                implemented=True,
                dependencies=(
                    "structured_logger", "event_bus", "task_scheduler",
                    "web_hunter", "deep_reader", "knowledge_vault",
                ),
                critical=False,
            )
        )
        self._config = config
        self._service = service
        self._dependencies = dependencies
        self._owns_service = service is None
        self._active = False

    @property
    def service(self) -> Optional[AutoLearnService]:
        return self._service

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_learning_config(base_dir=self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = AutoLearnService(
                config=cfg,
                hunter=deps.get("hunter"),
                reader=deps.get("reader"),
                vault=deps.get("vault"),
                event_bus=self.context.event_bus,
                logger=self.context.logger,
                scheduler=self.context.scheduler,
            )
            self._owns_service = True
        self._active = True
        self._service.start()
        self._service._emit(
            "auto_learn.module.started",
            {
                "phase": "07",
                "scheduling_enabled": self._service.config.scheduling_enabled,
                "scheduled": self._service.scheduled,
                "paused": self._service.paused,
                "model_retraining": False,
            },
        )

    def stop(self) -> None:
        self._active = False
        if self._service is not None:
            self._service.stop()
            if self._owns_service:
                self._service.close()
                self._service = None

    def health_check(self) -> ModuleHealth:
        if not self._active or self._service is None:
            return ModuleHealth(healthy=False, message="inactive")
        st = self._service.status()
        msg = (
            f"{'PAUSED' if st['paused'] else 'SCHEDULED' if st['scheduled'] else 'MANUAL'} · "
            f"{st['stats']['total_runs']} runs · {st['stats']['total_learned_items']} learned items"
        )
        return ModuleHealth(healthy=True, message=msg, details=st["stats"])

    def status_details(self) -> Dict[str, Any]:
        return self._service.status() if self._service is not None else {}
