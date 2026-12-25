"""
DARCK NEURAL CORE — Core Engine Interfaces & State Contracts (Phase 02)
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any, Dict, List, Optional

if TYPE_CHECKING:
    from .config import CoreConfig
    from .event_bus import EventBus
    from .logging_system import StructuredLogger
    from .scheduler import TaskScheduler


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class EngineState(str, Enum):
    """Lifecycle states of the central NeuralCoreEngine."""

    STOPPED = "stopped"
    INITIALIZING = "initializing"
    OPERATIONAL = "operational"
    DEGRADED = "degraded"
    SHUTTING_DOWN = "shutting_down"
    FAILED = "failed"


class ModuleState(str, Enum):
    """Honest lifecycle states distinguishing operational, inactive, and unavailable modules."""

    REGISTERED = "registered"
    STARTING = "starting"
    OPERATIONAL = "operational"
    DEGRADED = "degraded"
    INACTIVE = "inactive"
    STOPPING = "stopping"
    FAILED = "failed"
    UNAVAILABLE = "unavailable"


@dataclass
class ModuleHealth:
    """Result returned by a module health check."""

    healthy: bool
    message: str = "ok"
    details: Dict[str, Any] = field(default_factory=dict)
    checked_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class ModuleDescriptor:
    """Static metadata describing a registered module or planned slot."""

    name: str
    display_name: str
    category: str
    description: str
    phase: str = "02"
    implemented: bool = True
    dependencies: tuple[str, ...] = ()
    enabled_by_default: bool = True
    critical: bool = False


@dataclass
class ModuleContext:
    """Runtime services injected into modules during lifecycle transitions."""

    config: "CoreConfig"
    event_bus: "EventBus"
    logger: "StructuredLogger"
    scheduler: "TaskScheduler"


class BaseModule(ABC):
    """Abstract lifecycle contract for all implemented engine modules."""

    descriptor: ModuleDescriptor

    def __init__(self, descriptor: ModuleDescriptor) -> None:
        self.descriptor = descriptor
        self._context: Optional[ModuleContext] = None

    def bind(self, context: ModuleContext) -> None:
        """Bind shared engine services before startup."""
        self._context = context

    @property
    def context(self) -> ModuleContext:
        if self._context is None:
            raise RuntimeError(f"Module '{self.descriptor.name}' is not bound to an engine context.")
        return self._context

    @abstractmethod
    def start(self) -> None:
        """Start module resources. Must be idempotent."""

    @abstractmethod
    def stop(self) -> None:
        """Stop and release module resources. Must be idempotent."""

    def health_check(self) -> ModuleHealth:
        """Return real health status for this module."""
        return ModuleHealth(healthy=True, message="operational")

    def status_details(self) -> Dict[str, Any]:
        """Return optional module-specific runtime telemetry."""
        return {}


@dataclass
class ModuleRecord:
    """Mutable runtime record tracked by ModuleRegistry."""

    descriptor: ModuleDescriptor
    state: ModuleState
    instance: Optional[BaseModule] = None
    last_error: Optional[str] = None
    last_error_at: Optional[str] = None
    error_count: int = 0
    recovery_attempts: int = 0
    started_at: Optional[str] = None
    stopped_at: Optional[str] = None
    last_health: Optional[ModuleHealth] = None
    disabled_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        details: Dict[str, Any] = {}
        if self.instance is not None and self.state in (ModuleState.OPERATIONAL, ModuleState.DEGRADED):
            try:
                details = self.instance.status_details()
            except Exception as exc:
                details = {"status_error": str(exc)}
        return {
            "name": self.descriptor.name,
            "display_name": self.descriptor.display_name,
            "category": self.descriptor.category,
            "description": self.descriptor.description,
            "phase": self.descriptor.phase,
            "implemented": self.descriptor.implemented,
            "critical": self.descriptor.critical,
            "dependencies": list(self.descriptor.dependencies),
            "state": self.state.value,
            "last_error": self.last_error,
            "last_error_at": self.last_error_at,
            "error_count": self.error_count,
            "recovery_attempts": self.recovery_attempts,
            "started_at": self.started_at,
            "stopped_at": self.stopped_at,
            "disabled_reason": self.disabled_reason,
            "health": (
                {
                    "healthy": self.last_health.healthy,
                    "message": self.last_health.message,
                    "details": self.last_health.details,
                    "checked_at": self.last_health.checked_at,
                }
                if self.last_health is not None
                else None
            ),
            "details": details,
        }


def categorize_module_counts(records: List[ModuleRecord]) -> Dict[str, int]:
    """Summarize module states accurately into operational, inactive, unavailable, and issue buckets."""
    counts = {
        "total": len(records),
        "operational": 0,
        "inactive": 0,
        "degraded": 0,
        "failed": 0,
        "unavailable": 0,
    }
    for rec in records:
        if rec.state == ModuleState.OPERATIONAL:
            counts["operational"] += 1
        elif rec.state == ModuleState.DEGRADED:
            counts["degraded"] += 1
        elif rec.state == ModuleState.FAILED:
            counts["failed"] += 1
        elif rec.state == ModuleState.UNAVAILABLE:
            counts["unavailable"] += 1
        else:
            counts["inactive"] += 1
    return counts
