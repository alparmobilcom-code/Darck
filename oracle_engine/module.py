"""
DARCK NEURAL CORE — Oracle Engine Neural Core Module Adapter (Phase 12)
Integrates the OracleEngineService into the ModuleRegistry with dependency-ordered
lifecycle, health checks and an honest status payload.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth

from .models import OracleConfig, load_oracle_config
from .service import OracleEngineService


class OracleEngineModule(BaseModule):
    """Managed Phase 12 module wrapping OracleEngineService."""

    def __init__(
        self,
        config: Optional[OracleConfig] = None,
        service: Optional[OracleEngineService] = None,
        dependencies: Optional[Dict[str, Any] | Callable[[], Dict[str, Any]]] = None,
    ) -> None:
        super().__init__(
            ModuleDescriptor(
                name="oracle_engine",
                display_name="Oracle Engine",
                category="intelligence",
                description=(
                    "Cognitive analyzer and decision support: intent classification, subtask "
                    "decomposition, multi-step planning, module routing, Knowledge Vault / "
                    "Shadow Memory retrieval, validation, uncertainty reporting, retry attempts "
                    "and a persisted decision log."
                ),
                phase="12",
                implemented=True,
                dependencies=("structured_logger", "event_bus", "knowledge_vault", "shadow_memory"),
                critical=False,
            )
        )
        self._config = config
        self._service = service
        self._owns_service = service is None
        self._dependencies = dependencies
        self._active = False

    @property
    def service(self) -> Optional[OracleEngineService]:
        return self._service

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_oracle_config(base_dir=self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = OracleEngineService(
                config=cfg,
                registry=deps.get("registry"),
                vault=deps.get("vault"),
                memory=deps.get("memory"),
                logger=self.context.logger,
                event_bus=self.context.event_bus,
            )
            self._owns_service = True
        self._active = True
        self._emit("oracle_engine.module.started", {"phase": "12"})

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        try:
            self.context.event_bus.publish(topic, payload, source="oracle_engine.module")
        except Exception:
            pass

    def stop(self) -> None:
        self._active = False
        if self._service is not None and self._owns_service:
            self._service.close()
            self._service = None

    def health_check(self) -> ModuleHealth:
        if not self._active or self._service is None:
            return ModuleHealth(healthy=False, message="inactive")
        try:
            status = self._service.status()
            stats = status.get("stats", {})
            return ModuleHealth(
                healthy=bool(status.get("ok")),
                message=(
                    f"decision log: {stats.get('total_decisions', 0)} decisions · "
                    f"db: {status.get('config', {}).get('resolved_db_path', 'n/a')}"
                ),
                details=stats,
            )
        except Exception as exc:
            return ModuleHealth(healthy=False, message=f"status error: {type(exc).__name__}")

    def status_details(self) -> Dict[str, Any]:
        return self._service.status() if self._service is not None else {}