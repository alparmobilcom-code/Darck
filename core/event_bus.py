"""
DARCK NEURAL CORE — Internal Event Bus (Phase 02)
Thread-safe pub/sub messaging with wildcard matching, bounded history, and handler isolation.
"""

from __future__ import annotations

import fnmatch
import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional

from .interfaces import utc_now_iso
from .logging_system import StructuredLogger

EventHandler = Callable[["Event"], Any]


@dataclass(frozen=True)
class Event:
    """Immutable event envelope dispatched across core subsystems."""

    event_id: str
    topic: str
    source: str
    payload: Dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "topic": self.topic,
            "source": self.source,
            "payload": self.payload,
            "timestamp": self.timestamp,
        }


@dataclass
class _Subscription:
    sub_id: str
    pattern: str
    handler: EventHandler


class EventBus:
    """Lightweight thread-safe publish/subscribe bus."""

    def __init__(self, history_size: int = 200, logger: Optional[StructuredLogger] = None) -> None:
        self._lock = threading.RLock()
        self._subscriptions: List[_Subscription] = []
        self._history: Deque[Event] = deque(maxlen=history_size)
        self._published_total: int = 0
        self._handler_errors: int = 0
        self._logger = logger

    def subscribe(self, topic_pattern: str, handler: EventHandler) -> str:
        """Subscribe to an exact topic or fnmatch wildcard pattern (e.g. 'module.*', '*')."""
        if not topic_pattern or not callable(handler):
            raise ValueError("topic_pattern must be non-empty and handler must be callable.")
        sub_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._subscriptions.append(_Subscription(sub_id=sub_id, pattern=topic_pattern, handler=handler))
        return sub_id

    def unsubscribe(self, sub_id: str) -> bool:
        """Remove a subscription by its ID. Returns True if removed."""
        with self._lock:
            before = len(self._subscriptions)
            self._subscriptions = [s for s in self._subscriptions if s.sub_id != sub_id]
            return len(self._subscriptions) < before

    def publish(self, topic: str, payload: Optional[Dict[str, Any]] = None, source: str = "core") -> Event:
        """Publish an event to matching subscribers with per-handler error isolation."""
        event = Event(
            event_id=uuid.uuid4().hex[:12],
            topic=topic,
            source=source,
            payload=dict(payload) if payload else {},
        )
        with self._lock:
            self._history.append(event)
            self._published_total += 1
            matching = [s for s in self._subscriptions if fnmatch.fnmatchcase(topic, s.pattern)]

        for sub in matching:
            try:
                sub.handler(event)
            except Exception as exc:
                with self._lock:
                    self._handler_errors += 1
                if self._logger is not None:
                    self._logger.error(
                        "core.event_bus",
                        f"Subscriber failed for topic '{topic}' (pattern='{sub.pattern}')",
                        error=exc,
                        sub_id=sub.sub_id,
                    )
        return event

    def recent_events(self, topic_filter: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        """Return newest-first list of recent events."""
        safe_limit = max(1, min(limit, 200))
        with self._lock:
            snap = list(self._history)
        out: List[Dict[str, Any]] = []
        for evt in reversed(snap):
            if topic_filter and not fnmatch.fnmatchcase(evt.topic, topic_filter):
                continue
            out.append(evt.to_dict())
            if len(out) >= safe_limit:
                break
        return out

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "subscriptions": len(self._subscriptions),
                "published_total": self._published_total,
                "handler_errors": self._handler_errors,
                "history_size": len(self._history),
                "history_capacity": self._history.maxlen,
            }

    def clear_subscriptions(self) -> None:
        with self._lock:
            self._subscriptions.clear()
