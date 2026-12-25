"""
DARCK NEURAL CORE — Multi-Model Intelligence module adapter (Phase 15)

Managed Phase 15 module wrapping MultiModelService into the ModuleRegistry
with dependency-ordered lifecycle, health checks and an honest status payload.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth

from .models import MultiModelConfig, load_multi_model_config
from .service import MultiModelService


class MultiModelIntelligenceModule(BaseModule):
    """Managed Phase 15 module wrapping MultiModelService."""

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        service: Optional[MultiModelService] = None,
        dependencies: Optional[Dict[str, Any] | Callable[[], Dict[str, Any]]] = None,
    ) -> None:
        super().__init__(
            ModuleDescriptor(
                name="multi_model_intelligence",
                display_name="Multi-Model Intelligence",
                category="intelligence",
                description=(
                    "Provider-agnostic model routing: OpenRouter, direct AI APIs, and local "
                    "Ollama adapters with separate text and vision model adapters. Free-only "
                    "default selection with automatic free fallback on model errors; paid "
                    "models strictly disabled unless explicitly permitted. Model capability "
                    "registry and per-model token/model usage tracking."
                ),
                phase="15",
                implemented=True,
                dependencies=("structured_logger", "event_bus"),
                critical=False,
            )
        )
        self._config = config
        self._service = service
        self._owns_service = service is None
        self._dependencies = dependencies
        self._active = False

    @property
    def service(self) -> Optional[MultiModelService]:
        return self._service

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_multi_model_config(self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = MultiModelService(
                base_dir=cfg.get("base_dir", self.context.config.base_dir) if isinstance(cfg, dict) else self.context.config.base_dir,
                config=cfg if isinstance(cfg, MultiModelConfig) else None,
                logger=self.context.logger,
                event_bus=self.context.event_bus,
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
        try:
            st = self._service.status()
            return ModuleHealth(
                healthy=bool(st.get("ok")),
                message="operational (provider-agnostic routing)",
                details=st,
            )
        except Exception as exc:  # pragma: no cover - defensive
            return ModuleHealth(healthy=False, message=f"status error: {type(exc).__name__}")

    def status_details(self) -> Dict[str, Any]:
        return self._service.status() if self._service is not None else {}
