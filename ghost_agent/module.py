"""
DARCK NEURAL CORE — Ghost Agent Neural Core Module Adapter (Phase 13)
Integrates the supervised Ghost Agent service into the ModuleRegistry lifecycle.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth

from .models import GhostConfig, load_ghost_config
from .service import GhostAgentService


class GhostAgentModule(BaseModule):
    """Managed Phase 13 module wrapping GhostAgentService."""

    def __init__(
        self,
        config: Optional[GhostConfig] = None,
        service: Optional[GhostAgentService] = None,
        dependencies: Optional[Dict[str, Any] | Callable[[], Dict[str, Any]]] = None,
    ) -> None:
        super().__init__(
            ModuleDescriptor(
                name="ghost_agent",
                display_name="Ghost Agent",
                category="agent",
                description=(
                    "Supervised digital agent: interprets requests, decomposes them into "
                    "dependency-ordered workflows, reads/analyzes project files, researches the "
                    "web through Web Hunter, processes documents through Deep Reader, prepares "
                    "backup-first file changes, and requires explicit approval for writes, "
                    "deletions, restricted commands and system changes. Supports stop/revoke, "
                    "resume after failures and rollback."
                ),
                phase="13",
                implemented=True,
                dependencies=("structured_logger", "event_bus", "task_scheduler"),
                critical=False,
            )
        )
        self._config = config
        self._service = service
        self._owns_service = service is None
        self._dependencies = dependencies
        self._active = False

    @property
    def service(self) -> Optional[GhostAgentService]:
        return self._service

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_ghost_config(base_dir=self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = GhostAgentService(
                config=cfg,
                code_intelligence=deps.get("code_intelligence"),
                web_hunter=deps.get("web_hunter"),
                deep_reader=deps.get("deep_reader"),
                event_bus=self.context.event_bus,
                logger=self.context.logger,
            )
            self._owns_service = True
        self._active = True
        self._emit("ghost_agent.module.started", {"phase": "13"})

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        try:
            self.context.event_bus.publish(topic, payload, source="ghost_agent.module")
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
                healthy=bool(status.get("operational")),
                message=(
                    f"workflows: {stats.get('workflows_total', 0)} · "
                    f"pending approvals: {stats.get('pending_approvals', 0)} · "
                    f"applied changes: {stats.get('applied_changes', 0)}"
                ),
                details=stats,
            )
        except Exception as exc:
            return ModuleHealth(healthy=False, message=f"status error: {type(exc).__name__}")

    def status_details(self) -> Dict[str, Any]:
        return self._service.status() if self._service is not None else {}