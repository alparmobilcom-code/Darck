"""
DARCK NEURAL CORE — robots.txt Compliance Cache (Phase 03)
Honors website robots.txt Disallow rules and Crawl-delay directives.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser


@dataclass(frozen=True)
class RobotsCheckResult:
    allowed: bool
    crawl_delay_s: Optional[float] = None
    reason: Optional[str] = None


class _CachedRobots:
    def __init__(self, parser: Optional[RobotFileParser], fetched_at: float, disallow_all: bool = False) -> None:
        self.parser = parser
        self.fetched_at = fetched_at
        self.disallow_all = disallow_all


class RobotsPolicyCache:
    """Thread-safe per-origin robots.txt cache with TTL expiration."""

    def __init__(
        self,
        user_agent: str,
        fetcher: Callable[[str], Tuple[Optional[int], str]],
        ttl_s: float = 3600.0,
    ) -> None:
        self._user_agent = user_agent
        self._fetcher = fetcher
        self._ttl_s = ttl_s
        self._lock = threading.RLock()
        self._cache: Dict[str, _CachedRobots] = {}

    def _origin(self, url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme.lower()}://{parts.netloc.lower()}"

    def check(self, url: str) -> RobotsCheckResult:
        origin = self._origin(url)
        now = time.monotonic()

        with self._lock:
            cached = self._cache.get(origin)
            if cached is not None and (now - cached.fetched_at) < self._ttl_s:
                return self._evaluate(cached, url)

        robots_url = f"{origin}/robots.txt"
        status, body = self._fetcher(robots_url)

        if status in (401, 403):
            entry = _CachedRobots(parser=None, fetched_at=now, disallow_all=True)
        elif status == 200 and body is not None:
            parser = RobotFileParser()
            parser.set_url(robots_url)
            parser.parse(body.splitlines())
            entry = _CachedRobots(parser=parser, fetched_at=now, disallow_all=False)
        else:
            # 404/410 or unreachable robots.txt: treat as no explicit Disallow rules recorded
            entry = _CachedRobots(parser=None, fetched_at=now, disallow_all=False)

        with self._lock:
            self._cache[origin] = entry
            return self._evaluate(entry, url)

    def _evaluate(self, entry: _CachedRobots, url: str) -> RobotsCheckResult:
        if entry.disallow_all:
            return RobotsCheckResult(
                allowed=False,
                reason="robots.txt returned 401/403 (access restricted; skipping respectfully).",
            )
        if entry.parser is None:
            return RobotsCheckResult(allowed=True)
        allowed = entry.parser.can_fetch(self._user_agent, url)
        delay: Optional[float] = None
        try:
            raw_delay = entry.parser.crawl_delay(self._user_agent)
            if raw_delay is not None:
                delay = float(raw_delay)
        except (TypeError, ValueError):
            delay = None
        if not allowed:
            return RobotsCheckResult(
                allowed=False,
                crawl_delay_s=delay,
                reason="Disallowed by robots.txt.",
            )
        return RobotsCheckResult(allowed=True, crawl_delay_s=delay)

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()
