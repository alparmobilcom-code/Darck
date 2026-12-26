"""
DARCK ASCENSION — Central Neural Core Engine Orchestrator (Phase 02)
Manages initialization, module lifecycle, task scheduling, event bus, health monitoring,
structured logging, configuration, and graceful shutdown.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import CoreConfig, load_config
from .event_bus import EventBus
from .health import HealthMonitor
from .interfaces import BaseModule, EngineState, ModuleContext, utc_now_iso
from .logging_system import StructuredLogger
from .modules import (
    EventBusModule,
    HealthMonitorModule,
    StructuredLoggerModule,
    TaskSchedulerModule,
    planned_unavailable_descriptors,
)
from .registry import ModuleRegistry
from .scheduler import TaskScheduler


class NeuralCoreEngine:
    """Central runtime coordinator for DARCK ASCENSION."""

    def __init__(self, config: Optional[CoreConfig] = None, register_defaults: bool = True) -> None:
        self._lock = threading.RLock()
        self.config: CoreConfig = config if config is not None else load_config()
        self.config.validate()

        self._state: EngineState = EngineState.STOPPED
        self._started_at: Optional[str] = None
        self._stopped_at: Optional[str] = None
        self._last_error: Optional[str] = None

        # Core services
        self.logger = StructuredLogger(
            log_path=self.config.resolved_log_path(),
            level=self.config.log_level,
            buffer_size=self.config.log_buffer_size,
            max_bytes=self.config.log_max_bytes,
            backup_count=self.config.log_backup_count,
        )
        self.event_bus = EventBus(history_size=self.config.event_history_size, logger=self.logger)
        self.scheduler = TaskScheduler(
            max_workers=self.config.max_workers,
            max_history=self.config.max_task_history,
            event_bus=self.event_bus,
            logger=self.logger,
        )
        self.health_monitor = HealthMonitor(
            base_dir=Path(self.config.base_dir),
            low_memory_threshold_mb=self.config.low_memory_threshold_mb,
        )
        self.registry = ModuleRegistry(
            event_bus=self.event_bus,
            logger=self.logger,
            max_recovery_attempts=self.config.max_recovery_attempts,
            recovery_backoff_s=self.config.recovery_backoff_s,
        )
        self.context = ModuleContext(
            config=self.config,
            event_bus=self.event_bus,
            logger=self.logger,
            scheduler=self.scheduler,
        )

        if register_defaults:
            self._register_default_modules()

    def _register_default_modules(self) -> None:
        """Register real core modules (Phase 02 + Phase 03 Web Hunter) plus honest UNAVAILABLE slots."""
        self.registry.register(StructuredLoggerModule(), self.context)
        self.registry.register(EventBusModule(), self.context)
        self.registry.register(TaskSchedulerModule(), self.context)
        self.registry.register(HealthMonitorModule(self.health_monitor), self.context)

        # Phase 03 — Web Hunter real module
        from web_hunter.module import WebHunterModule
        self.web_hunter_module = WebHunterModule()
        self.registry.register(self.web_hunter_module, self.context)

        # Phase 04 — Deep Reader real module (integrates Knowledge Vault store)
        from deep_reader.module import DeepReaderModule
        self.deep_reader_module = DeepReaderModule()
        self.registry.register(self.deep_reader_module, self.context)

        # Phase 05 — Persistent Knowledge Vault real module
        from knowledge_vault.module import KnowledgeVaultModule
        self.knowledge_vault_module = KnowledgeVaultModule()
        self.registry.register(self.knowledge_vault_module, self.context)

        # Phase 06 — Persistent Shadow Memory real module (DARCKCHAT GPT retrieval)
        from shadow_memory.module import ShadowMemoryModule
        self.shadow_memory_module = ShadowMemoryModule()
        self.registry.register(self.shadow_memory_module, self.context)

        # Phase 07 — Controlled Auto Learn public-source research scheduler
        from auto_learn.module import AutoLearnModule
        self.auto_learn_module = AutoLearnModule(
            dependencies=lambda: {
                "hunter": self.web_hunter,
                "reader": self.deep_reader,
                "vault": self.knowledge_vault,
            }
        )
        self.registry.register(self.auto_learn_module, self.context)

        # Phase 09 — Dark Shield security protection subsystem
        from dark_shield.module import DarkShieldModule
        self.dark_shield_module = DarkShieldModule()
        self.registry.register(self.dark_shield_module, self.context)

        # Phase 08 — Code Intelligence safe static analysis & change governance
        from code_intelligence.module import CodeIntelligenceModule
        self.code_intelligence_module = CodeIntelligenceModule()
        self.registry.register(self.code_intelligence_module, self.context)

        # Phase 05 — Dark Dev Studio extends Code Intelligence
        from dark_dev_studio import DarkDevStudioModule
        self.dark_dev_studio_module = DarkDevStudioModule(
            dependencies=lambda: {
                "code_intelligence": self.code_intelligence,
            }
        )
        self.registry.register(self.dark_dev_studio_module, self.context)

        # Phase 06 — Dark Personality Core
        from dark_personality_core import DarkPersonalityCoreModule
        self.dark_personality_core_module = DarkPersonalityCoreModule()
        self.registry.register(self.dark_personality_core_module, self.context)

        # Phase 10 — Dark Evolution controlled self-improvement proposal system
        from dark_evolution.module import DarkEvolutionModule
        self.dark_evolution_module = DarkEvolutionModule()
        self.registry.register(self.dark_evolution_module, self.context)

        # Phase 11 — Ascension Chat own full-featured chat system
        from ascension_chat.module import AscensionChatModule
        self.ascension_chat_module = AscensionChatModule(
            dependencies=lambda: {
                "vault": self.knowledge_vault,
                "memory": self.shadow_memory,
                "dark_shield": self.dark_shield,
                "code_intelligence": self.code_intelligence,
                "dark_evolution": self.dark_evolution,
                "web_hunter": self.web_hunter,
                "deep_reader": self.deep_reader,
            }
        )
        self.registry.register(self.ascension_chat_module, self.context)

        # Phase 12 — Oracle Engine cognitive analyzer / decision support
        from oracle_engine.module import OracleEngineModule
        self.oracle_engine_module = OracleEngineModule(
            dependencies=lambda: {
                "registry": self.registry,
                "vault": self.knowledge_vault,
                "memory": self.shadow_memory,
            }
        )
        self.registry.register(self.oracle_engine_module, self.context)

        # Phase 13 — Ghost Agent supervised workflow/agent layer
        from ghost_agent.module import GhostAgentModule
        self.ghost_agent_module = GhostAgentModule(
            dependencies=lambda: {
                "code_intelligence": self.code_intelligence,
                "web_hunter": self.web_hunter,
                "deep_reader": self.deep_reader,
            }
        )
        self.registry.register(self.ghost_agent_module, self.context)

        # Phase 04 — Dark Autonomy extends Ghost Agent and Task Scheduler
        from dark_autonomy import DarkAutonomyModule
        self.dark_autonomy_module = DarkAutonomyModule(
            dependencies=lambda: {
                "ghost_agent": self.ghost_agent,
                "scheduler": self.scheduler,
            }
        )
        self.registry.register(self.dark_autonomy_module, self.context)

        # Phase 14 — DARCK Ascension Simulation Engine
        from simulation_engine.module import SimulationEngineModule
        self.simulation_engine_module = SimulationEngineModule(
            dependencies=lambda: {
                "oracle": self.oracle_engine,
            }
        )
        self.registry.register(self.simulation_engine_module, self.context)

        # Phase 07-08 — Dark Reality Engine (expands simulation_engine with what-if + expected-vs-actual)
        from dark_reality_engine import DarkRealityEngineModule
        self.dark_reality_engine_module = DarkRealityEngineModule(
            dependencies=lambda: {
                "simulation_engine": self.simulation_engine,
            }
        )
        self.registry.register(self.dark_reality_engine_module, self.context)

        # Phase 07-08 — Dark Digital Twin (read-only status/dependency snapshot)
        from dark_digital_twin import DarkDigitalTwinModule
        self.dark_digital_twin_module = DarkDigitalTwinModule(
            dependencies=lambda: {
                "engine": self,
            }
        )
        self.registry.register(self.dark_digital_twin_module, self.context)

        # Phase 15 — Multi-Model Intelligence
        from multi_model_intelligence.module import MultiModelIntelligenceModule
        from multi_model_intelligence.models import MultiModelConfig
        mm_cfg = MultiModelConfig(
            openrouter_api_key=self.config.openrouter_api_key,
            openrouter_base_url=self.config.openrouter_base_url,
            allow_paid_models=self.config.allow_paid_apis,
        )
        self.multi_model_intelligence_module = MultiModelIntelligenceModule(config=mm_cfg)
        self.registry.register(self.multi_model_intelligence_module, self.context)

        # Phase 16 — Vision Intelligence
        from vision_intelligence import VisionIntelligenceModule
        self.vision_intelligence_module = VisionIntelligenceModule(
            dependencies=lambda: {
                "multi_model": self.multi_model_intelligence,
            }
        )
        self.registry.register(self.vision_intelligence_module, self.context)

        # Phase 17 — Voice Interface
        from voice_interface import VoiceInterfaceModule
        self.voice_interface_module = VoiceInterfaceModule(
            dependencies=lambda: {
                "ascension_chat": self.ascension_chat,
            }
        )
        self.registry.register(self.voice_interface_module, self.context)

        # Phase 02 — Cognitive Architect
        from cognitive_architect import CognitiveArchitectModule
        self.cognitive_architect_module = CognitiveArchitectModule(
            dependencies=lambda: {
                "engine": self,
            }
        )
        self.registry.register(self.cognitive_architect_module, self.context)

        # Phase 18 — Continuous Evaluation
        from continuous_evaluation import ContinuousEvaluationModule
        self.continuous_evaluation_module = ContinuousEvaluationModule(
            dependencies=lambda: {
                "engine": self,
            }
        )
        self.registry.register(self.continuous_evaluation_module, self.context)

        # Phase 03 — Dark Omniscience
        from dark_omniscience import OmniscienceModule
        self.dark_omniscience_module = OmniscienceModule(
            dependencies=lambda: {
                "web_hunter": self.web_hunter,
                "deep_reader": self.deep_reader,
                "knowledge_vault": self.knowledge_vault,
            }
        )
        self.registry.register(self.dark_omniscience_module, self.context)
        for desc in planned_unavailable_descriptors():
            self.registry.register_unavailable(
                desc,
                reason=f"Not implemented yet (planned for Phase {desc.phase}).",
            )

    @property
    def web_hunter(self):
        """Return active WebHunterService instance if operational, else None."""
        mod = getattr(self, "web_hunter_module", None)
        return mod.service if mod is not None else None

    @property
    def deep_reader(self):
        """Return active DeepReaderService instance if operational, else None."""
        mod = getattr(self, "deep_reader_module", None)
        return mod.service if mod is not None else None

    @property
    def knowledge_vault(self):
        """Return active KnowledgeVaultService instance if operational, else None."""
        mod = getattr(self, "knowledge_vault_module", None)
        return mod.service if mod is not None else None

    @property
    def shadow_memory(self):
        """Return active ShadowMemoryService instance if operational, else None."""
        mod = getattr(self, "shadow_memory_module", None)
        return mod.service if mod is not None else None

    @property
    def auto_learn(self):
        """Return active AutoLearnService instance if operational, else None."""
        mod = getattr(self, "auto_learn_module", None)
        return mod.service if mod is not None else None

    @property
    def code_intelligence(self):
        """Return active CodeIntelligenceService instance if operational, else None."""
        mod = getattr(self, "code_intelligence_module", None)
        return mod.service if mod is not None else None

    @property
    def dark_dev_studio(self):
        """Return active DevStudioService instance if operational, else None."""
        mod = getattr(self, "dark_dev_studio_module", None)
        return mod.service if mod is not None else None

    @property
    def dark_personality_core(self):
        """Return active PersonalityService instance if operational, else None."""
        mod = getattr(self, "dark_personality_core_module", None)
        return mod.service if mod is not None else None

    @property
    def dark_shield(self):
        """Return active DarkShieldService instance if operational, else None."""
        mod = getattr(self, "dark_shield_module", None)
        return mod.service if mod is not None else None

    @property
    def dark_evolution(self):
        """Return active DarkEvolutionService instance if operational, else None."""
        mod = getattr(self, "dark_evolution_module", None)
        return mod.service if mod is not None else None

    @property
    def ascension_chat(self):
        """Return active AscensionChatService instance if operational, else None."""
        mod = getattr(self, "ascension_chat_module", None)
        return mod.service if mod is not None else None

    @property
    def oracle_engine(self):
        """Return active OracleEngineService instance if operational, else None."""
        mod = getattr(self, "oracle_engine_module", None)
        return mod.service if mod is not None else None

    @property
    def multi_model_intelligence(self):
        """Return active MultiModelService instance if operational, else None."""
        mod = getattr(self, "multi_model_intelligence_module", None)
        return mod.service if mod is not None else None

    @property
    def vision_intelligence(self):
        """Return active VisionService instance if operational, else None."""
        mod = getattr(self, "vision_intelligence_module", None)
        return mod.service if mod is not None else None

    @property
    def voice_interface(self):
        """Return active VoiceService instance if operational, else None."""
        mod = getattr(self, "voice_interface_module", None)
        return mod.service if mod is not None else None

    @property
    def cognitive_architect(self):
        """Return active CognitiveArchitectService instance if operational, else None."""
        mod = getattr(self, "cognitive_architect_module", None)
        return mod.service if mod is not None else None

    @property
    def continuous_evaluation(self):
        """Return active ContinuousEvaluationService instance if operational, else None."""
        mod = getattr(self, "continuous_evaluation_module", None)
        return mod.service if mod is not None else None

    @property
    def dark_omniscience(self):
        """Return active OmniscienceService instance if operational, else None."""
        mod = getattr(self, "dark_omniscience_module", None)
        return mod.service if mod is not None else None

    @property
    def ghost_agent(self):
        """Return active GhostAgentService instance if operational, else None."""
        mod = getattr(self, "ghost_agent_module", None)
        return mod.service if mod is not None else None

    @property
    def dark_autonomy(self):
        """Return active AutonomyService instance if operational, else None."""
        mod = getattr(self, "dark_autonomy_module", None)
        return mod.service if mod is not None else None

    @property
    def simulation_engine(self):
        """Return active SimulationEngineService instance if operational, else None."""
        mod = getattr(self, "simulation_engine_module", None)
        return mod.service if mod is not None else None

    @property
    def dark_reality_engine(self):
        """Return active RealityService instance if operational, else None."""
        mod = getattr(self, "dark_reality_engine_module", None)
        return mod.service if mod is not None else None

    @property
    def dark_digital_twin(self):
        """Return active TwinService instance if operational, else None."""
        mod = getattr(self, "dark_digital_twin_module", None)
        return mod.service if mod is not None else None

    def register_module(self, module: BaseModule) -> None:
        """Register an additional custom BaseModule with the engine."""
        self.registry.register(module, self.context)

    @property
    def state(self) -> EngineState:
        with self._lock:
            return self._state

    @property
    def is_running(self) -> bool:
        return self.state in (EngineState.OPERATIONAL, EngineState.DEGRADED)

    def start(self) -> Dict[str, Any]:
        """Initialize and start the central engine and all enabled modules."""
        with self._lock:
            if self._state in (EngineState.OPERATIONAL, EngineState.DEGRADED):
                return self.get_status()
            self._state = EngineState.INITIALIZING
            self._last_error = None

        self.logger.info(
            "core.engine",
            "Initializing DARCK ASCENSION engine (Phase 02)",
            environment=self.config.environment,
            max_workers=self.config.max_workers,
        )
        self.health_monitor.reset_uptime()

        try:
            disabled = set(self.config.disabled_modules)
            self.registry.start_all(disabled_modules=disabled)
            self._recompute_state()
            with self._lock:
                self._started_at = utc_now_iso()
                self._stopped_at = None

            self.event_bus.publish(
                "engine.started",
                {"state": self.state.value, "modules": self.registry.summary_counts()},
                source="core.engine",
            )
            self.logger.info("core.engine", f"Engine startup finished with state '{self.state.value}'")
            return self.get_status()

        except Exception as exc:
            with self._lock:
                self._state = EngineState.FAILED
                self._last_error = f"{type(exc).__name__}: {exc}"
            self.logger.error("core.engine", "Fatal error during engine startup", error=exc)
            self.event_bus.publish("engine.failed", {"error": str(exc)}, source="core.engine")
            raise

    def shutdown(self) -> Dict[str, Any]:
        """Gracefully stop all modules, background workers, and flush logs."""
        with self._lock:
            if self._state == EngineState.STOPPED:
                return self.get_status()
            self._state = EngineState.SHUTTING_DOWN

        self.logger.info("core.engine", "Shutting down DARCK ASCENSION engine")
        self.event_bus.publish("engine.stopping", {}, source="core.engine")

        try:
            self.registry.stop_all()
            if self.scheduler.is_running:
                self.scheduler.stop(timeout_s=self.config.shutdown_timeout_s)
        finally:
            with self._lock:
                self._state = EngineState.STOPPED
                self._stopped_at = utc_now_iso()
            self.event_bus.publish("engine.stopped", {}, source="core.engine")
            self.logger.info("core.engine", "Engine shutdown complete")
            self.logger.close()

        return self.get_status()

    def _recompute_state(self) -> EngineState:
        counts = self.registry.summary_counts()
        with self._lock:
            if self._state in (EngineState.STOPPED, EngineState.SHUTTING_DOWN):
                return self._state
            if counts["failed"] > 0 or counts["degraded"] > 0 or self.registry.has_critical_failure():
                self._state = EngineState.DEGRADED
            else:
                self._state = EngineState.OPERATIONAL
            return self._state

    def run_health_check(self, auto_recover: bool = True) -> Dict[str, Any]:
        """Execute active module health checks and capture fresh host metrics."""
        self.registry.check_all_health(auto_recover=auto_recover)
        self.health_monitor.collect()
        self._recompute_state()
        return self.get_status()

    def start_module(self, name: str) -> Dict[str, Any]:
        result = self.registry.start_module(name, attempt_recovery=True)
        self._recompute_state()
        return result

    def stop_module(self, name: str) -> Dict[str, Any]:
        result = self.registry.stop_module(name, reason="Stopped by operator")
        self._recompute_state()
        return result

    def restart_module(self, name: str) -> Dict[str, Any]:
        result = self.registry.restart_module(name)
        self._recompute_state()
        return result

    def get_modules(self) -> List[Dict[str, Any]]:
        return self.registry.list_modules()

    def get_tasks(self) -> Dict[str, Any]:
        return self.scheduler.snapshot()

    def get_events(self, topic: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        return self.event_bus.recent_events(topic_filter=topic, limit=limit)

    def get_logs(
        self,
        level: Optional[str] = None,
        source: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        return self.logger.query(level=level, source=source, search=search, limit=limit)

    def get_status(self) -> Dict[str, Any]:
        """Return complete real-time status snapshot for API and dashboard UI."""
        health = self.health_monitor.collect()
        module_counts = self.registry.summary_counts()
        scheduler_snap = self.scheduler.snapshot()
        bus_stats = self.event_bus.stats()
        log_stats = self.logger.stats()

        with self._lock:
            state_val = self._state.value
            started_at = self._started_at
            stopped_at = self._stopped_at
            last_error = self._last_error

        return {
            "engine": {
                "name": self.config.app_name,
                "phase": "02",
                "state": state_val,
                "running": self.is_running,
                "started_at": started_at,
                "stopped_at": stopped_at,
                "last_error": last_error,
                "environment": self.config.environment,
            },
            "health": health.to_dict(),
            "modules": {
                "summary": module_counts,
                "items": self.registry.list_modules(),
            },
            "scheduler": {
                "running": scheduler_snap["running"],
                "max_workers": scheduler_snap["max_workers"],
                "active_count": scheduler_snap["active_count"],
                "total_executed": scheduler_snap["total_executed"],
                "total_failed": scheduler_snap["total_failed"],
            },
            "event_bus": bus_stats,
            "logging": log_stats,
            "data_mode": "live_engine",
        }
