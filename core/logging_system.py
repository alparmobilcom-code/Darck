"""
DARCK NEURAL CORE — Structured Logging & Error Handling (Phase 02)
Writes JSONL rotating logs to disk and keeps a bounded in-memory ring buffer for UI inspection.
"""

from __future__ import annotations

import json
import logging
import threading
import traceback
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

from .interfaces import utc_now_iso

_LEVEL_MAP = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "WARN": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}


class StructuredLogger:
    """Thread-safe structured JSONL logger with bounded in-memory query buffer."""

    def __init__(
        self,
        log_path: Path,
        level: str = "INFO",
        buffer_size: int = 300,
        max_bytes: int = 2 * 1024 * 1024,
        backup_count: int = 3,
    ) -> None:
        self._lock = threading.RLock()
        self._log_path = Path(log_path)
        self._buffer: Deque[Dict[str, Any]] = deque(maxlen=buffer_size)
        self._counts: Dict[str, int] = {"DEBUG": 0, "INFO": 0, "WARNING": 0, "ERROR": 0, "CRITICAL": 0}
        self._level_num = _LEVEL_MAP.get(level.upper(), logging.INFO)
        self._level_name = level.upper() if level.upper() != "WARN" else "WARNING"
        self._closed = False
        self._handler: Optional[RotatingFileHandler] = None
        self._py_logger = logging.getLogger(f"darck_neural_core.{id(self)}")
        self._py_logger.setLevel(logging.DEBUG)
        self._py_logger.propagate = False

        self._setup_file_handler(max_bytes, backup_count)

    def _setup_file_handler(self, max_bytes: int, backup_count: int) -> None:
        try:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                filename=str(self._log_path),
                maxBytes=max_bytes,
                backupCount=backup_count,
                encoding="utf-8",
            )
            handler.setFormatter(logging.Formatter("%(message)s"))
            self._py_logger.addHandler(handler)
            self._handler = handler
        except OSError as exc:
            # Keep functioning with in-memory buffer if log path is read-only
            self._record_internal(
                level="WARNING",
                source="core.logging",
                message=f"File logging unavailable ({self._log_path}): {exc}",
                context={},
                error=None,
            )

    def _record_internal(
        self,
        level: str,
        source: str,
        message: str,
        context: Optional[Dict[str, Any]] = None,
        error: Optional[BaseException] = None,
    ) -> Dict[str, Any]:
        norm_level = "WARNING" if level.upper() == "WARN" else level.upper()
        entry: Dict[str, Any] = {
            "timestamp": utc_now_iso(),
            "level": norm_level,
            "source": source,
            "message": message,
            "context": context or {},
        }
        if error is not None:
            entry["error_type"] = type(error).__name__
            entry["error_message"] = str(error)
            entry["traceback"] = "".join(
                traceback.format_exception(type(error), error, error.__traceback__)
            )[-1500:]

        with self._lock:
            self._buffer.append(entry)
            self._counts[norm_level] = self._counts.get(norm_level, 0) + 1
            if self._handler is not None and not self._closed:
                try:
                    py_lvl = _LEVEL_MAP.get(norm_level, logging.INFO)
                    self._py_logger.log(py_lvl, json.dumps(entry, ensure_ascii=False))
                except Exception:
                    # Never allow logging failure to crash engine threads
                    pass
        return entry

    def log(
        self,
        level: str,
        source: str,
        message: str,
        context: Optional[Dict[str, Any]] = None,
        error: Optional[BaseException] = None,
    ) -> Optional[Dict[str, Any]]:
        norm_level = "WARNING" if level.upper() == "WARN" else level.upper()
        if _LEVEL_MAP.get(norm_level, logging.INFO) < self._level_num:
            return None
        return self._record_internal(norm_level, source, message, context=context, error=error)

    def debug(self, source: str, message: str, **context: Any) -> Optional[Dict[str, Any]]:
        return self.log("DEBUG", source, message, context=context)

    def info(self, source: str, message: str, **context: Any) -> Optional[Dict[str, Any]]:
        return self.log("INFO", source, message, context=context)

    def warning(self, source: str, message: str, error: Optional[BaseException] = None, **context: Any) -> Optional[Dict[str, Any]]:
        return self.log("WARNING", source, message, context=context, error=error)

    def error(self, source: str, message: str, error: Optional[BaseException] = None, **context: Any) -> Optional[Dict[str, Any]]:
        return self.log("ERROR", source, message, context=context, error=error)

    def query(
        self,
        level: Optional[str] = None,
        source: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Return newest-first filtered entries from the in-memory buffer."""
        lvl_filter = level.upper() if level and level.upper() != "ALL" else None
        if lvl_filter == "WARN":
            lvl_filter = "WARNING"
        src_filter = source.lower() if source else None
        q = search.strip().lower() if search else None
        safe_limit = max(1, min(limit, 500))

        with self._lock:
            snapshot = list(self._buffer)

        results: List[Dict[str, Any]] = []
        for entry in reversed(snapshot):
            if lvl_filter and entry["level"] != lvl_filter:
                continue
            if src_filter and src_filter not in entry["source"].lower():
                continue
            if q:
                hay = f"{entry['source']} {entry['message']} {json.dumps(entry['context'])}".lower()
                if q not in hay:
                    continue
            results.append(entry)
            if len(results) >= safe_limit:
                break
        return results

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "level": self._level_name,
                "buffered_entries": len(self._buffer),
                "buffer_capacity": self._buffer.maxlen,
                "log_file": str(self._log_path),
                "file_handler_active": self._handler is not None and not self._closed,
                "counts": dict(self._counts),
            }

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._handler is not None:
                try:
                    self._handler.flush()
                    self._handler.close()
                except Exception:
                    pass
                self._py_logger.removeHandler(self._handler)
                self._handler = None
