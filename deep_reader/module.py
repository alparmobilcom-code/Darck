"""
DARCK NEURAL CORE — Deep Reader Neural Core Module Adapter (Phase 04)
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth

from .models import ReaderConfig, load_reader_config
from .service import DeepReaderService


class DeepReaderModule(BaseModule):
    """Managed Phase 04 module wrapping DeepReaderService."""

    def __init__(
        self,
        config: Optional[ReaderConfig] = None,
        service: Optional[DeepReaderService] = None,
    ) -> None:
        super().__init__(
            ModuleDescriptor(
                name="deep_reader",
                display_name="Deep Reader",
                category="cognition",
                description="7-format document analysis engine integrated with Knowledge Vault.",
                phase="04",
                implemented=True,
                dependencies=("structured_logger", "event_bus", "task_scheduler"),
                critical=False,
            )
        )
        self._config = config
        self._service = service
        self._owns_service = service is None
        self._active = False

    @property
    def service(self) -> Optional[DeepReaderService]:
        return self._service

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_reader_config(base_dir=self.context.config.base_dir)
            self._service = DeepReaderService(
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
            message=f"{st['vault']['documents_indexed']} docs · summarizer: {st['summarizer_provider']}",
            details=st["vault"],
        )

    def status_details(self) -> Dict[str, Any]:
        return self._service.status() if self._service is not None else {}
