"""
DARCK NEURAL CORE — Core Module Adapters & Planned Subsystem Slots (Phase 02)
Clearly distinguishes real operational Phase 02 modules from UNAVAILABLE future phases.
"""

from __future__ import annotations

from typing import Any, Dict, List

from .health import HealthMonitor
from .interfaces import BaseModule, ModuleDescriptor, ModuleHealth


class StructuredLoggerModule(BaseModule):
    """Lifecycle wrapper exposing the real StructuredLogger as a managed module."""

    def __init__(self) -> None:
        super().__init__(
            ModuleDescriptor(
                name="structured_logger",
                display_name="Structured Logger",
                category="core",
                description="JSONL rotating file logger with bounded in-memory ring buffer.",
                phase="02",
                implemented=True,
                critical=True,
            )
        )
        self._active = False

    def start(self) -> None:
        self._active = True

    def stop(self) -> None:
        self._active = False

    def health_check(self) -> ModuleHealth:
        stats = self.context.logger.stats()
        healthy = self._active and stats["buffered_entries"] >= 0
        return ModuleHealth(
            healthy=healthy,
            message="operational" if healthy else "inactive",
            details={"file_handler_active": stats["file_handler_active"]},
        )

    def status_details(self) -> Dict[str, Any]:
        return self.context.logger.stats()


class EventBusModule(BaseModule):
    """Lifecycle wrapper exposing the real EventBus as a managed module."""

    def __init__(self) -> None:
        super().__init__(
            ModuleDescriptor(
                name="event_bus",
                display_name="Event Bus",
                category="core",
                description="Thread-safe publish/subscribe bus with wildcard routing and error isolation.",
                phase="02",
                implemented=True,
                dependencies=("structured_logger",),
                critical=True,
            )
        )
        self._active = False

    def start(self) -> None:
        self._active = True

    def stop(self) -> None:
        self._active = False

    def health_check(self) -> ModuleHealth:
        stats = self.context.event_bus.stats()
        return ModuleHealth(
            healthy=self._active,
            message="operational" if self._active else "inactive",
            details={"subscriptions": stats["subscriptions"], "published_total": stats["published_total"]},
        )

    def status_details(self) -> Dict[str, Any]:
        return self.context.event_bus.stats()


class TaskSchedulerModule(BaseModule):
    """Lifecycle wrapper managing the real background TaskScheduler worker pool."""

    def __init__(self) -> None:
        super().__init__(
            ModuleDescriptor(
                name="task_scheduler",
                display_name="Task Scheduler",
                category="core",
                description="Bounded background thread pool and periodic interval task manager.",
                phase="02",
                implemented=True,
                dependencies=("structured_logger", "event_bus"),
                critical=True,
            )
        )

    def start(self) -> None:
        self.context.scheduler.start()

    def stop(self) -> None:
        self.context.scheduler.stop(timeout_s=self.context.config.shutdown_timeout_s)

    def health_check(self) -> ModuleHealth:
        running = self.context.scheduler.is_running
        snap = self.context.scheduler.snapshot()
        return ModuleHealth(
            healthy=running,
            message="operational" if running else "scheduler stopped",
            details={"active_tasks": snap["active_count"], "max_workers": snap["max_workers"]},
        )

    def status_details(self) -> Dict[str, Any]:
        snap = self.context.scheduler.snapshot()
        return {
            "running": snap["running"],
            "max_workers": snap["max_workers"],
            "active_count": snap["active_count"],
            "total_executed": snap["total_executed"],
            "total_failed": snap["total_failed"],
        }


class HealthMonitorModule(BaseModule):
    """Lifecycle wrapper collecting real host/RAM/disk metrics and scheduling periodic checks."""

    def __init__(self, monitor: HealthMonitor) -> None:
        super().__init__(
            ModuleDescriptor(
                name="health_monitor",
                display_name="Health Monitor",
                category="core",
                description="Real Windows/POSIX RAM, process RSS, disk, and thread monitor.",
                phase="02",
                implemented=True,
                dependencies=("structured_logger", "event_bus", "task_scheduler"),
                critical=False,
            )
        )
        self._monitor = monitor
        self._task_id: str | None = None

    def start(self) -> None:
        self._monitor.collect()
        if self._task_id is None and self.context.scheduler.is_running:
            self._task_id = self.context.scheduler.schedule_interval(
                name="core.health_snapshot",
                fn=self._poll_once,
                interval_s=self.context.config.health_check_interval_s,
                run_immediately=False,
            )

    def stop(self) -> None:
        if self._task_id is not None:
            self.context.scheduler.cancel(self._task_id)
            self._task_id = None

    def _poll_once(self) -> None:
        snap = self._monitor.collect()
        self.context.event_bus.publish("health.snapshot", snap.to_dict(), source="health_monitor")
        if snap.low_memory_warning:
            self.context.logger.warning(
                "health_monitor",
                "Low system memory detected",
                memory_available_mb=snap.memory_available_mb,
            )

    def health_check(self) -> ModuleHealth:
        snap = self._monitor.last_snapshot() or self._monitor.collect()
        # Host RAM pressure is surfaced as a real warning/telemetry detail;
        # the monitor module itself remains operational so the engine does not loop-restart it.
        msg = "low memory warning" if snap.low_memory_warning else "operational"
        return ModuleHealth(
            healthy=True,
            message=msg,
            details={
                "memory_available_mb": snap.memory_available_mb,
                "process_rss_mb": snap.process_rss_mb,
                "thread_count": snap.thread_count,
                "low_memory_warning": snap.low_memory_warning,
            },
        )

    def status_details(self) -> Dict[str, Any]:
        snap = self._monitor.last_snapshot()
        return snap.to_dict() if snap is not None else {}


def planned_unavailable_descriptors() -> List[ModuleDescriptor]:
    """
    Explicitly list future-phase subsystems as NOT IMPLEMENTED / UNAVAILABLE.
    Nothing here is simulated or faked as operational.

    All currently planned subsystems are real implemented modules:
    - Phase 08 code_intelligence (registered directly by the engine)
    - Phase 09 dark_shield (registered directly by the engine)
    - Phase 10 dark_evolution (registered directly by the engine)
    so this list is intentionally empty; no UNAVAILABLE slots remain.
    """
    return []
