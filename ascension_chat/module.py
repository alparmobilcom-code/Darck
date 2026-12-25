"""
DARCK NEURAL CORE — Ascension Chat Neural Core Module Adapter (Phase 11)
Integrates the Ascension Chat conversation service into the ModuleRegistry.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth

from .models import ChatConfig, load_chat_config
from .service import AscensionChatService


class AscensionChatModule(BaseModule):
    """Managed Phase 11 module wrapping AscensionChatService."""

    def __init__(
        self,
        config: Optional[ChatConfig] = None,
        service: Optional[AscensionChatService] = None,
        dependencies: Optional[Dict[str, Any] | Callable[[], Dict[str, Any]]] = None,
    ) -> None:
        super().__init__(
            ModuleDescriptor(
                name="ascension_chat",
                display_name="Ascension Chat",
                category="interface",
                description=(
                    "Own full-featured Ascension Chat system: persistent conversations, streaming responses, "
                    "file/image uploads, provider-independent AI adapters (backend-only API keys), Vision "
                    "Intelligence, ORACLE ENGINE, GHOST AGENT background tasks, SIMULATION ENGINE, and "
                    "Knowledge Vault / Shadow Memory grounding."
                ),
                phase="11",
                implemented=True,
                dependencies=(
                    "structured_logger", "event_bus", "knowledge_vault", "shadow_memory",
                    "dark_shield", "code_intelligence", "dark_evolution",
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
    def service(self) -> Optional[AscensionChatService]:
        return self._service

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_chat_config(base_dir=self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = AscensionChatService(
                config=cfg,
                dependencies=lambda: self._dependencies() if callable(self._dependencies) else (self._dependencies or {}),
                event_bus=self.context.event_bus,
                logger=self.context.logger,
            )
            self._owns_service = True
        self._active = True
        self._service._emit(
            "ascension_chat.module.started",
            {
                "phase": "11",
                "default_provider": self._service.config.default_provider,
                "api_keys_in_backend_only": True,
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
        st = self._service.storage.stats()
        return ModuleHealth(
            healthy=True,
            message=(
                f"{st['conversations']} conversations · {st['messages']} messages · "
                f"{st['attachments']} attachments · {st['runs_active']} active runs"
            ),
            details=st,
        )

    def status_details(self) -> Dict[str, Any]:
        return self._service.status() if self._service is not None else {}
