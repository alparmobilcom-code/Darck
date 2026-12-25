"""
DARCK NEURAL CORE — Oracle Engine Decision Store (Phase 12)
SQLite persistence for the decision process: every analysis attempt, the selected
module, evidence, validation and the final Hungarian response are logged.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import DecisionRecord


class DecisionStore:
    """Thread-safe SQLite store for Oracle Engine decisions."""

    def __init__(self, db_path: Path | str, max_records: int = 2000) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._max_records = max(100, int(max_records))
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout = 5000")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS oracle_decisions (
                decision_id TEXT PRIMARY KEY,
                request TEXT NOT NULL,
                actor TEXT NOT NULL,
                status TEXT NOT NULL,
                intent TEXT NOT NULL,
                selected_module TEXT NOT NULL,
                attempt_count INTEGER NOT NULL,
                retry_of TEXT,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_oracle_decisions_created ON oracle_decisions(created_at)"
        )
        self._conn.commit()

    @property
    def db_path(self) -> Path:
        return self._db_path

    def record(self, record: DecisionRecord) -> str:
        payload = json.dumps(record.to_dict(), ensure_ascii=False, sort_keys=True)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO oracle_decisions
                (decision_id, request, actor, status, intent, selected_module,
                 attempt_count, retry_of, payload, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.decision_id,
                    record.request,
                    record.actor,
                    record.status,
                    record.attempts[-1].classification.intent if record.attempts else "ambiguous",
                    record.attempts[-1].selection.module if record.attempts else "clarification",
                    len(record.attempts),
                    record.retry_of,
                    payload,
                    record.created_at,
                ),
            )
            self._conn.execute(
                "DELETE FROM oracle_decisions WHERE decision_id NOT IN "
                "(SELECT decision_id FROM oracle_decisions ORDER BY created_at DESC LIMIT ?)",
                (self._max_records,),
            )
            self._conn.commit()
        return record.decision_id

    def _row_to_dict(self, row: sqlite3.Row, full: bool) -> Dict[str, Any]:
        payload = json.loads(row["payload"])
        if not full:
            return {
                "decision_id": row["decision_id"],
                "request": row["request"],
                "actor": row["actor"],
                "status": row["status"],
                "status_label_hu": payload.get("status_label_hu", row["status"]),
                "intent": row["intent"],
                "selected_module": row["selected_module"],
                "attempt_count": row["attempt_count"],
                "retry_of": row["retry_of"],
                "created_at": row["created_at"],
            }
        payload["_summary"] = {
            "intent": row["intent"],
            "selected_module": row["selected_module"],
            "attempt_count": row["attempt_count"],
            "retry_of": row["retry_of"],
        }
        return payload

    def get(self, decision_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM oracle_decisions WHERE decision_id = ?", (decision_id,)
            ).fetchone()
        return None if row is None else self._row_to_dict(row, full=True)

    def list(self, limit: int = 50) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM oracle_decisions ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_dict(row, full=False) for row in rows]

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            total = self._conn.execute("SELECT COUNT(*) FROM oracle_decisions").fetchone()[0]
            by_status = {
                row["status"]: row["count"]
                for row in self._conn.execute(
                    "SELECT status, COUNT(*) AS count FROM oracle_decisions GROUP BY status"
                ).fetchall()
            }
            last = self._conn.execute(
                "SELECT created_at, decision_id, status FROM oracle_decisions ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
        return {
            "total_decisions": total,
            "by_status": by_status,
            "max_records": self._max_records,
            "last_decision": (
                {"decision_id": last["decision_id"], "created_at": last["created_at"], "status": last["status"]}
                if last is not None else None
            ),
        }

    def close(self) -> None:
        with self._lock:
            self._conn.close()