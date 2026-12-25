"""
DARCK NEURAL CORE — Simulation Engine module adapter (Phase 14)

Managed Phase 14 module wrapping SimulationEngineService into the ModuleRegistry
with dependency-ordered lifecycle, health checks and an honest status payload.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth

from .models import load_simulation_config
from .service import SimulationEngineService


class SimulationEngineModule(BaseModule):
    """Managed Phase 14 module wrapping SimulationEngineService."""

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        service: Optional[SimulationEngineService] = None,
        dependencies: Optional[Dict[str, Any] | Callable[[], Dict[str, Any]]] = None,
    ) -> None:
        super().__init__(
            ModuleDescriptor(
                name="simulation_engine",
                display_name="DARCK Ascension Simulation Engine",
                category="simulation",
                description=(
                    "Simulation environment for modeling scenarios, plans and potential "
                    "outcomes. Scenario creation, outcome comparison, risk analysis, run "
                    "lifecycle (start/pause/stop/complete), result storage, history review "
                    "and report generation. Hypothetical only — no external operations."
                ),
                phase="14",
                implemented=True,
                dependencies=("structured_logger", "event_bus", "oracle_engine"),
                critical=False,
            )
        )
        self._config = config
        self._service = service
        self._owns_service = service is None
        self._dependencies = dependencies
        self._active = False

    @property
    def service(self) -> Optional[SimulationEngineService]:
        return self._service

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_simulation_config(self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = SimulationEngineService(
                base_dir=cfg.get("base_dir", self.context.config.base_dir) if isinstance(cfg, dict) else self.context.config.base_dir,
                oracle=deps.get("oracle"),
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
                message="operational (hypothetical-only simulations)",
                details=st,
            )
        except Exception as exc:  # pragma: no cover - defensive
            return ModuleHealth(healthy=False, message=f"status error: {type(exc).__name__}")

    def status_details(self) -> Dict[str, Any]:
        return self._service.status() if self._service is not None else {}
