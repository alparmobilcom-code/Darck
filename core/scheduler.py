"""
DARCK NEURAL CORE — Lightweight Task Scheduler & Background Task Manager (Phase 02)
Uses a bounded worker pool (default 2 threads) + single ticker thread for Windows 4 GB RAM efficiency.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Deque, Dict, List, Optional

from .event_bus import EventBus
from .interfaces import utc_now_iso
from .logging_system import StructuredLogger


class TaskState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class TaskRecord:
    """Observable metadata for a scheduled or one-shot background task."""

    task_id: str
    name: str
    kind: str  # "oneshot" | "interval"
    state: TaskState = TaskState.PENDING
    interval_s: Optional[float] = None
    next_run_monotonic: float = 0.0
    created_at: str = field(default_factory=utc_now_iso)
    last_started_at: Optional[str] = None
    last_finished_at: Optional[str] = None
    last_duration_ms: Optional[float] = None
    run_count: int = 0
    error_count: int = 0
    last_error: Optional[str] = None
    cancelled: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "name": self.name,
            "kind": self.kind,
            "state": self.state.value,
            "interval_s": self.interval_s,
            "created_at": self.created_at,
            "last_started_at": self.last_started_at,
            "last_finished_at": self.last_finished_at,
            "last_duration_ms": round(self.last_duration_ms, 2) if self.last_duration_ms is not None else None,
            "run_count": self.run_count,
            "error_count": self.error_count,
            "last_error": self.last_error,
        }


@dataclass
class _ScheduledEntry:
    record: TaskRecord
    fn: Callable[..., Any]
    args: tuple[Any, ...]
    kwargs: Dict[str, Any]
    in_flight: bool = False


class TaskScheduler:
    """Thread-safe background task manager supporting delayed and periodic tasks."""

    def __init__(
        self,
        max_workers: int = 2,
        max_history: int = 120,
        event_bus: Optional[EventBus] = None,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self._max_workers = max(1, max_workers)
        self._max_history = max(10, max_history)
        self._event_bus = event_bus
        self._logger = logger

        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stop_event = threading.Event()
        self._entries: Dict[str, _ScheduledEntry] = {}
        self._history: Deque[Dict[str, Any]] = deque(maxlen=self._max_history)
        self._executor: Optional[ThreadPoolExecutor] = None
        self._ticker: Optional[threading.Thread] = None
        self._running = False
        self._total_executed = 0
        self._total_failed = 0

    def start(self) -> None:
        """Start worker pool and scheduler ticker thread."""
        with self._lock:
            if self._running:
                return
            self._stop_event.clear()
            self._wake.clear()
            self._executor = ThreadPoolExecutor(
                max_workers=self._max_workers,
                thread_name_prefix="dnc-worker",
            )
            self._ticker = threading.Thread(target=self._run_loop, name="dnc-scheduler", daemon=True)
            self._running = True
            self._ticker.start()
        if self._logger:
            self._logger.info("core.scheduler", "Task scheduler started", max_workers=self._max_workers)

    def stop(self, timeout_s: float = 5.0) -> None:
        """Stop accepting new dispatches and cleanly shut down worker threads."""
        with self._lock:
            if not self._running:
                return
            self._running = False
            self._stop_event.set()
            self._wake.set()
            ticker = self._ticker
            executor = self._executor
            self._ticker = None
            self._executor = None

        if ticker is not None:
            ticker.join(timeout=timeout_s)
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=True)
        if self._logger:
            self._logger.info("core.scheduler", "Task scheduler stopped cleanly")

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def submit(
        self,
        name: str,
        fn: Callable[..., Any],
        *args: Any,
        delay_s: float = 0.0,
        **kwargs: Any,
    ) -> str:
        """Schedule a one-shot or delayed task on the background pool."""
        if not callable(fn):
            raise ValueError("Task callable must be callable.")
        task_id = uuid.uuid4().hex[:12]
        rec = TaskRecord(
            task_id=task_id,
            name=name,
            kind="oneshot",
            next_run_monotonic=time.monotonic() + max(0.0, delay_s),
        )
        entry = _ScheduledEntry(record=rec, fn=fn, args=args, kwargs=kwargs)
        with self._lock:
            if not self._running:
                raise RuntimeError("TaskScheduler is not running.")
            self._entries[task_id] = entry
            self._wake.set()
        return task_id

    def schedule_interval(
        self,
        name: str,
        fn: Callable[..., Any],
        interval_s: float,
        *args: Any,
        run_immediately: bool = False,
        **kwargs: Any,
    ) -> str:
        """Schedule a recurring periodic task."""
        if not callable(fn):
            raise ValueError("Task callable must be callable.")
        if interval_s < 0.05:
            raise ValueError("interval_s must be >= 0.05 seconds.")
        task_id = uuid.uuid4().hex[:12]
        first_run = time.monotonic() if run_immediately else (time.monotonic() + interval_s)
        rec = TaskRecord(
            task_id=task_id,
            name=name,
            kind="interval",
            interval_s=interval_s,
            next_run_monotonic=first_run,
        )
        entry = _ScheduledEntry(record=rec, fn=fn, args=args, kwargs=kwargs)
        with self._lock:
            if not self._running:
                raise RuntimeError("TaskScheduler is not running.")
            self._entries[task_id] = entry
            self._wake.set()
        return task_id

    def cancel(self, task_id: str) -> bool:
        """Cancel a pending or recurring task."""
        with self._lock:
            entry = self._entries.get(task_id)
            if entry is None:
                return False
            entry.record.cancelled = True
            entry.record.state = TaskState.CANCELLED
            if not entry.in_flight:
                self._history.append(entry.record.to_dict())
                del self._entries[task_id]
            self._wake.set()
            return True

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            now = time.monotonic()
            to_dispatch: List[_ScheduledEntry] = []
            sleep_for = 0.5

            with self._lock:
                for entry in list(self._entries.values()):
                    if entry.record.cancelled or entry.in_flight:
                        continue
                    wait_s = entry.record.next_run_monotonic - now
                    if wait_s <= 0:
                        entry.in_flight = True
                        entry.record.state = TaskState.RUNNING
                        to_dispatch.append(entry)
                    elif wait_s < sleep_for:
                        sleep_for = wait_s
                executor = self._executor

            if executor is not None:
                for entry in to_dispatch:
                    try:
                        executor.submit(self._execute_entry, entry)
                    except RuntimeError:
                        # Executor shutting down
                        with self._lock:
                            entry.in_flight = False
                        return

            self._wake.wait(timeout=max(0.02, sleep_for))
            self._wake.clear()

    def _execute_entry(self, entry: _ScheduledEntry) -> None:
        started_perf = time.perf_counter()
        with self._lock:
            entry.record.last_started_at = utc_now_iso()
            entry.record.run_count += 1

        err: Optional[Exception] = None
        try:
            entry.fn(*entry.args, **entry.kwargs)
        except Exception as exc:
            err = exc

        duration_ms = (time.perf_counter() - started_perf) * 1000.0
        with self._lock:
            entry.in_flight = False
            entry.record.last_finished_at = utc_now_iso()
            entry.record.last_duration_ms = duration_ms
            self._total_executed += 1

            if err is not None:
                entry.record.error_count += 1
                entry.record.last_error = f"{type(err).__name__}: {err}"
                entry.record.state = TaskState.FAILED
                self._total_failed += 1
            elif entry.record.cancelled:
                entry.record.state = TaskState.CANCELLED
            else:
                entry.record.state = TaskState.COMPLETED

            # Handle rescheduling vs retirement
            if entry.record.kind == "interval" and not entry.record.cancelled and self._running:
                entry.record.next_run_monotonic = time.monotonic() + (entry.record.interval_s or 1.0)
                if entry.record.state != TaskState.FAILED:
                    entry.record.state = TaskState.PENDING
                self._history.append(entry.record.to_dict())
                self._wake.set()
            else:
                self._history.append(entry.record.to_dict())
                self._entries.pop(entry.record.task_id, None)

        if err is not None:
            if self._logger:
                self._logger.error(
                    "core.scheduler",
                    f"Background task '{entry.record.name}' failed",
                    error=err,
                    task_id=entry.record.task_id,
                )
            if self._event_bus:
                self._event_bus.publish(
                    "task.failed",
                    {"task_id": entry.record.task_id, "name": entry.record.name, "error": str(err)},
                    source="core.scheduler",
                )
        elif self._event_bus:
            self._event_bus.publish(
                "task.completed",
                {
                    "task_id": entry.record.task_id,
                    "name": entry.record.name,
                    "duration_ms": round(duration_ms, 2),
                },
                source="core.scheduler",
            )

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            entry = self._entries.get(task_id)
            if entry is not None:
                return entry.record.to_dict()
            for item in reversed(self._history):
                if item["task_id"] == task_id:
                    return item
            return None

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            active = [e.record.to_dict() for e in self._entries.values()]
            history = list(reversed(self._history))[:30]
            return {
                "running": self._running,
                "max_workers": self._max_workers,
                "active_count": len(active),
                "total_executed": self._total_executed,
                "total_failed": self._total_failed,
                "active_tasks": active,
                "recent_history": history,
            }
