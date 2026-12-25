"""
DARCK NEURAL CORE — Module Registry & Lifecycle Manager (Phase 02)
Handles dependency-ordered startup/shutdown, honest unavailable slots, and safe failure recovery.
"""

from __future__ import annotations

import threading
import time
from typing import Dict, List, Optional, Set

from .event_bus import EventBus
from .interfaces import (
    BaseModule,
    ModuleContext,
    ModuleDescriptor,
    ModuleHealth,
    ModuleRecord,
    ModuleState,
    categorize_module_counts,
    utc_now_iso,
)
from .logging_system import StructuredLogger


class ModuleRegistry:
    """Thread-safe registry for module lifecycle management and safe recovery."""

    def __init__(
        self,
        event_bus: EventBus,
        logger: StructuredLogger,
        max_recovery_attempts: int = 2,
        recovery_backoff_s: float = 0.25,
    ) -> None:
        self._lock = threading.RLock()
        self._records: Dict[str, ModuleRecord] = {}
        self._event_bus = event_bus
        self._logger = logger
        self._max_recovery_attempts = max_recovery_attempts
        self._recovery_backoff_s = recovery_backoff_s

    def register(self, module: BaseModule, context: ModuleContext) -> ModuleRecord:
        """Register an implemented BaseModule instance."""
        name = module.descriptor.name
        with self._lock:
            if name in self._records:
                raise ValueError(f"Module '{name}' is already registered.")
            module.bind(context)
            record = ModuleRecord(
                descriptor=module.descriptor,
                state=ModuleState.REGISTERED,
                instance=module,
            )
            self._records[name] = record

        self._logger.info("core.registry", f"Registered module '{name}'", phase=module.descriptor.phase)
        self._event_bus.publish(
            "module.registered",
            {"module": name, "implemented": True, "state": record.state.value},
            source="core.registry",
        )
        return record

    def register_unavailable(self, descriptor: ModuleDescriptor, reason: str) -> ModuleRecord:
        """Register a planned/unimplemented module honestly as UNAVAILABLE."""
        if descriptor.implemented:
            raise ValueError("Use register() for implemented modules.")
        with self._lock:
            if descriptor.name in self._records:
                raise ValueError(f"Module '{descriptor.name}' is already registered.")
            record = ModuleRecord(
                descriptor=descriptor,
                state=ModuleState.UNAVAILABLE,
                instance=None,
                disabled_reason=reason,
            )
            self._records[descriptor.name] = record
        return record

    def _startup_order(self) -> List[str]:
        """Topologically sort implemented modules honoring declared dependencies."""
        with self._lock:
            impl_names = [n for n, r in self._records.items() if r.descriptor.implemented]
            deps_map = {n: self._records[n].descriptor.dependencies for n in impl_names}

        ordered: List[str] = []
        visiting: Set[str] = set()
        visited: Set[str] = set()

        def visit(name: str) -> None:
            if name in visited:
                return
            if name in visiting:
                raise ValueError(f"Circular module dependency detected involving '{name}'.")
            visiting.add(name)
            for dep in deps_map.get(name, ()):
                if dep in deps_map:
                    visit(dep)
            visiting.remove(name)
            visited.add(name)
            ordered.append(name)

        for n in impl_names:
            visit(n)
        return ordered

    def start_module(self, name: str, attempt_recovery: bool = True) -> Dict[str, object]:
        """Start a single implemented module with dependency verification and error containment."""
        with self._lock:
            rec = self._records.get(name)
            if rec is None:
                return {"ok": False, "module": name, "error": "Module not found.", "state": "missing"}
            if rec.state == ModuleState.UNAVAILABLE or rec.instance is None:
                return {
                    "ok": False,
                    "module": name,
                    "error": rec.disabled_reason or "Module is not implemented in this phase.",
                    "state": ModuleState.UNAVAILABLE.value,
                }
            if rec.state == ModuleState.OPERATIONAL:
                return {"ok": True, "module": name, "state": rec.state.value, "message": "Already operational."}

            # Check implemented dependencies
            missing_deps = []
            for dep in rec.descriptor.dependencies:
                dep_rec = self._records.get(dep)
                if dep_rec is None or dep_rec.state != ModuleState.OPERATIONAL:
                    missing_deps.append(dep)
            if missing_deps:
                msg = f"Dependencies not operational: {', '.join(missing_deps)}"
                rec.last_error = msg
                rec.last_error_at = utc_now_iso()
                rec.state = ModuleState.INACTIVE
                return {"ok": False, "module": name, "error": msg, "state": rec.state.value}

            rec.state = ModuleState.STARTING
            instance = rec.instance

        try:
            instance.start()
            health = instance.health_check()
            with self._lock:
                rec.last_health = health
                rec.started_at = utc_now_iso()
                rec.stopped_at = None
                rec.disabled_reason = None
                if health.healthy:
                    rec.state = ModuleState.OPERATIONAL
                else:
                    rec.state = ModuleState.DEGRADED
                    rec.last_error = health.message
                    rec.last_error_at = utc_now_iso()

            self._logger.info("core.registry", f"Module '{name}' started ({rec.state.value})")
            self._event_bus.publish(
                "module.started",
                {"module": name, "state": rec.state.value, "healthy": health.healthy},
                source="core.registry",
            )
            return {"ok": health.healthy, "module": name, "state": rec.state.value}

        except Exception as exc:
            self._handle_module_failure(rec, exc, action="start")
            if attempt_recovery:
                recovered = self.recover_module(name)
                if recovered:
                    return {"ok": True, "module": name, "state": rec.state.value, "recovered": True}
            return {"ok": False, "module": name, "state": rec.state.value, "error": str(exc)}

    def stop_module(self, name: str, reason: str = "Stopped cleanly") -> Dict[str, object]:
        """Stop an implemented module cleanly."""
        with self._lock:
            rec = self._records.get(name)
            if rec is None:
                return {"ok": False, "module": name, "error": "Module not found.", "state": "missing"}
            if rec.state == ModuleState.UNAVAILABLE or rec.instance is None:
                return {
                    "ok": False,
                    "module": name,
                    "error": rec.disabled_reason or "Module is unavailable.",
                    "state": ModuleState.UNAVAILABLE.value,
                }
            if rec.state in (ModuleState.INACTIVE, ModuleState.REGISTERED):
                rec.state = ModuleState.INACTIVE
                return {"ok": True, "module": name, "state": rec.state.value, "message": "Already inactive."}
            rec.state = ModuleState.STOPPING
            instance = rec.instance

        try:
            instance.stop()
            with self._lock:
                rec.state = ModuleState.INACTIVE
                rec.stopped_at = utc_now_iso()
                rec.disabled_reason = reason
                rec.last_health = ModuleHealth(healthy=False, message="inactive")
            self._logger.info("core.registry", f"Module '{name}' stopped", reason=reason)
            self._event_bus.publish(
                "module.stopped",
                {"module": name, "state": rec.state.value, "reason": reason},
                source="core.registry",
            )
            return {"ok": True, "module": name, "state": rec.state.value}
        except Exception as exc:
            self._handle_module_failure(rec, exc, action="stop")
            return {"ok": False, "module": name, "state": rec.state.value, "error": str(exc)}

    def restart_module(self, name: str) -> Dict[str, object]:
        """Reset error counters and perform a clean stop + start cycle."""
        with self._lock:
            rec = self._records.get(name)
            if rec is None:
                return {"ok": False, "module": name, "error": "Module not found.", "state": "missing"}
            if rec.state == ModuleState.UNAVAILABLE:
                return {
                    "ok": False,
                    "module": name,
                    "error": rec.disabled_reason or "Module is unavailable.",
                    "state": ModuleState.UNAVAILABLE.value,
                }
            rec.recovery_attempts = 0

        if rec.state in (ModuleState.OPERATIONAL, ModuleState.DEGRADED, ModuleState.FAILED):
            self.stop_module(name, reason="Restart requested")
        return self.start_module(name, attempt_recovery=False)

    def _handle_module_failure(self, rec: ModuleRecord, exc: Exception, action: str) -> None:
        with self._lock:
            rec.error_count += 1
            rec.last_error = f"{type(exc).__name__}: {exc}"
            rec.last_error_at = utc_now_iso()
            rec.state = ModuleState.DEGRADED if rec.recovery_attempts < self._max_recovery_attempts else ModuleState.FAILED
            state_val = rec.state.value
        self._logger.error(
            "core.registry",
            f"Module '{rec.descriptor.name}' failed during {action}",
            error=exc,
            error_count=rec.error_count,
            state=state_val,
        )
        self._event_bus.publish(
            "module.error",
            {"module": rec.descriptor.name, "action": action, "error": str(exc), "state": state_val},
            source="core.registry",
        )

    def recover_module(self, name: str) -> bool:
        """Attempt bounded stop/start recovery with short backoff. Returns True if recovered."""
        with self._lock:
            rec = self._records.get(name)
            if rec is None or rec.instance is None or rec.state == ModuleState.UNAVAILABLE:
                return False

        while True:
            with self._lock:
                if rec.recovery_attempts >= self._max_recovery_attempts:
                    rec.state = ModuleState.FAILED
                    self._event_bus.publish(
                        "module.failed",
                        {
                            "module": name,
                            "attempts": rec.recovery_attempts,
                            "last_error": rec.last_error,
                        },
                        source="core.registry",
                    )
                    return False
                rec.recovery_attempts += 1
                attempt_no = rec.recovery_attempts
                delay = self._recovery_backoff_s * attempt_no
                rec.state = ModuleState.DEGRADED

            self._logger.warning(
                "core.registry",
                f"Attempting recovery {attempt_no}/{self._max_recovery_attempts} for module '{name}'",
                backoff_s=delay,
            )
            if delay > 0:
                time.sleep(delay)

            try:
                rec.instance.stop()
            except Exception:
                pass

            try:
                rec.instance.start()
                health = rec.instance.health_check()
                with self._lock:
                    rec.last_health = health
                    if health.healthy:
                        rec.state = ModuleState.OPERATIONAL
                        rec.started_at = utc_now_iso()
                        self._logger.info("core.registry", f"Module '{name}' recovered on attempt {attempt_no}")
                        self._event_bus.publish(
                            "module.recovered",
                            {"module": name, "attempt": attempt_no},
                            source="core.registry",
                        )
                        return True
                    rec.last_error = health.message
                    rec.last_error_at = utc_now_iso()
            except Exception as exc:
                with self._lock:
                    rec.error_count += 1
                    rec.last_error = f"{type(exc).__name__}: {exc}"
                    rec.last_error_at = utc_now_iso()
                self._logger.error(
                    "core.registry",
                    f"Recovery attempt {attempt_no} failed for module '{name}'",
                    error=exc,
                )

    def start_all(self, disabled_modules: Optional[Set[str]] = None) -> Dict[str, object]:
        """Start all enabled implemented modules in dependency order."""
        disabled = disabled_modules or set()
        results: Dict[str, object] = {}
        for name in self._startup_order():
            with self._lock:
                rec = self._records[name]
            if name in disabled or not rec.descriptor.enabled_by_default:
                with self._lock:
                    rec.state = ModuleState.INACTIVE
                    rec.disabled_reason = "Disabled in configuration"
                results[name] = {"ok": True, "state": ModuleState.INACTIVE.value, "skipped": True}
                self._logger.info("core.registry", f"Module '{name}' left inactive (disabled by config)")
                continue
            results[name] = self.start_module(name, attempt_recovery=True)
        return results

    def stop_all(self) -> None:
        """Stop all active implemented modules in reverse dependency order."""
        for name in reversed(self._startup_order()):
            with self._lock:
                rec = self._records[name]
                should_stop = rec.state in (ModuleState.OPERATIONAL, ModuleState.DEGRADED, ModuleState.STARTING)
            if should_stop:
                self.stop_module(name, reason="Engine shutdown")

    def check_all_health(self, auto_recover: bool = True) -> List[Dict[str, object]]:
        """Run health_check() across active modules and trigger recovery when unhealthy."""
        with self._lock:
            active_names = [
                n for n, r in self._records.items()
                if r.instance is not None and r.state in (ModuleState.OPERATIONAL, ModuleState.DEGRADED)
            ]

        reports: List[Dict[str, object]] = []
        for name in active_names:
            with self._lock:
                rec = self._records[name]
                inst = rec.instance
            try:
                health = inst.health_check() if inst is not None else ModuleHealth(False, "missing instance")
                with self._lock:
                    rec.last_health = health
                    if health.healthy:
                        rec.state = ModuleState.OPERATIONAL
                    else:
                        rec.last_error = health.message
                        rec.last_error_at = utc_now_iso()
                        rec.state = ModuleState.DEGRADED
                if not health.healthy and auto_recover:
                    self.recover_module(name)
            except Exception as exc:
                self._handle_module_failure(rec, exc, action="health_check")
                if auto_recover:
                    self.recover_module(name)
            reports.append(self.get_module(name) or {})
        return reports

    def get_module(self, name: str) -> Optional[Dict[str, object]]:
        with self._lock:
            rec = self._records.get(name)
            return rec.to_dict() if rec is not None else None

    def list_modules(self) -> List[Dict[str, object]]:
        with self._lock:
            return [rec.to_dict() for rec in self._records.values()]

    def summary_counts(self) -> Dict[str, int]:
        with self._lock:
            return categorize_module_counts(list(self._records.values()))

    def has_critical_failure(self) -> bool:
        with self._lock:
            return any(
                r.descriptor.critical and r.state in (ModuleState.FAILED, ModuleState.DEGRADED)
                for r in self._records.values()
            )
