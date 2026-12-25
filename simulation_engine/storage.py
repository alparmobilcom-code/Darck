"""
DARCK NEURAL CORE — Simulation Engine SQLite Storage (Phase 14)

Thread-safe, WAL-enabled SQLite store with per-thread connections, a global
write lock and busy_timeout so concurrent readers/writers never fail with
"database is locked". Tuned for Windows 10/11 with 4 GB RAM.

Tables (3NF):
  simulation_scenarios   — scenario definitions (conditions/variables as JSON)
  simulation_outcomes    — hypothetical vs measured outcomes per scenario
  simulation_runs        — run lifecycle (start/pause/stop/complete)
  simulation_reports     — generated comparison/risk/scenario reports
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import (
    Outcome,
    ReportType,
    RunStatus,
    Scenario,
    ScenarioStatus,
    SimulationReport,
    SimulationRun,
    utc_now_iso,
)

_BUSY_TIMEOUT_MS = 5000


class SimulationStorage:
    """Thread-safe, WAL-enabled SQLite store for Phase 14 Simulation Engine."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._local = threading.local()
        self._conns_lock = threading.Lock()
        self._all_conns: List[sqlite3.Connection] = []
        self._init_db()

    # -- Connection handling -------------------------------------------------

    def _get_conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(str(self.db_path), timeout=10.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS};")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA foreign_keys = ON;")
            self._local.conn = conn
            with self._conns_lock:
                self._all_conns.append(conn)
        return conn

    def close(self) -> None:
        """Close every per-thread connection owned by this storage."""
        with self._conns_lock:
            conns = list(self._all_conns)
            self._all_conns.clear()
        for conn in conns:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        self._local = threading.local()

    # -- Schema --------------------------------------------------------------

    def _init_db(self) -> None:
        with self._lock:
            conn = self._get_conn()
            with conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS simulation_scenarios (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        description TEXT NOT NULL DEFAULT '',
                        conditions TEXT NOT NULL DEFAULT '{}',
                        variables TEXT NOT NULL DEFAULT '{}',
                        created_at TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'draft'
                    );
                    CREATE INDEX IF NOT EXISTS idx_sim_scen_status ON simulation_scenarios(status);
                    CREATE INDEX IF NOT EXISTS idx_sim_scen_created ON simulation_scenarios(created_at DESC);

                    CREATE TABLE IF NOT EXISTS simulation_outcomes (
                        id TEXT PRIMARY KEY,
                        scenario_id TEXT NOT NULL,
                        label TEXT NOT NULL,
                        probability REAL NOT NULL,
                        impact REAL NOT NULL,
                        risk REAL NOT NULL,
                        predicted INTEGER NOT NULL DEFAULT 1,
                        measured INTEGER NOT NULL DEFAULT 0,
                        measured_value REAL,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (scenario_id) REFERENCES simulation_scenarios(id) ON DELETE CASCADE
                    );
                    CREATE INDEX IF NOT EXISTS idx_sim_outcome_scenario ON simulation_outcomes(scenario_id, predicted DESC);
                    CREATE INDEX IF NOT EXISTS idx_sim_outcome_measured ON simulation_outcomes(scenario_id, measured);

                    CREATE TABLE IF NOT EXISTS simulation_runs (
                        id TEXT PRIMARY KEY,
                        scenario_id TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'running',
                        started_at TEXT NOT NULL,
                        ended_at TEXT,
                        results TEXT NOT NULL DEFAULT '{}',
                        FOREIGN KEY (scenario_id) REFERENCES simulation_scenarios(id) ON DELETE CASCADE
                    );
                    CREATE INDEX IF NOT EXISTS idx_sim_run_scenario ON simulation_runs(scenario_id, started_at DESC);
                    CREATE INDEX IF NOT EXISTS idx_sim_run_status ON simulation_runs(status);

                    CREATE TABLE IF NOT EXISTS simulation_reports (
                        id TEXT PRIMARY KEY,
                        scenario_id TEXT NOT NULL,
                        title TEXT NOT NULL,
                        report_type TEXT NOT NULL,
                        content TEXT NOT NULL DEFAULT '{}',
                        generated_at TEXT NOT NULL,
                        FOREIGN KEY (scenario_id) REFERENCES simulation_scenarios(id) ON DELETE CASCADE
                    );
                    CREATE INDEX IF NOT EXISTS idx_sim_report_scenario ON simulation_reports(scenario_id, generated_at DESC);
                    """
                )

    # -- Helpers -------------------------------------------------------------

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value or {}, ensure_ascii=False)

    @staticmethod
    def _parse_json(raw: Optional[str]) -> Any:
        if raw is None or raw == "":
            return {}
        return json.loads(raw)

    # -- Scenarios -----------------------------------------------------------

    def save_scenario(self, s: Scenario) -> None:
        with self._lock:
            conn = self._get_conn()
            with conn:
                conn.execute(
                    """
                    INSERT INTO simulation_scenarios
                        (id, name, description, conditions, variables, created_at, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        name = excluded.name,
                        description = excluded.description,
                        conditions = excluded.conditions,
                        variables = excluded.variables,
                        status = excluded.status
                    """,
                    (
                        s.id,
                        s.name,
                        s.description,
                        self._json(s.conditions),
                        self._json(s.variables),
                        s.created_at,
                        s.status,
                    ),
                )

    def get_scenario(self, sid: str) -> Optional[Scenario]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM simulation_scenarios WHERE id = ?", (sid,)
            ).fetchone()
            return self._scenario_from_row(row) if row is not None else None

    @staticmethod
    def _scenario_from_row(row: sqlite3.Row) -> Scenario:
        return Scenario(
            id=row["id"],
            name=row["name"],
            description=row["description"],
            conditions=SimulationStorage._parse_json(row["conditions"]),
            variables=SimulationStorage._parse_json(row["variables"]),
            created_at=row["created_at"],
            status=row["status"],
        )

    def list_scenarios(self, status: Optional[str] = None) -> List[Scenario]:
        with self._lock:
            conn = self._get_conn()
            if status:
                rows = conn.execute(
                    "SELECT * FROM simulation_scenarios WHERE status = ? ORDER BY created_at DESC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM simulation_scenarios ORDER BY created_at DESC"
                ).fetchall()
            return [self._scenario_from_row(r) for r in rows]

    def count_scenarios(self) -> int:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT COUNT(*) AS c FROM simulation_scenarios"
            ).fetchone()
            return int(row["c"]) if row else 0

    def delete_scenario(self, sid: str) -> bool:
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    "DELETE FROM simulation_scenarios WHERE id = ?", (sid,)
                )
                return cur.rowcount > 0

    # -- Outcomes ------------------------------------------------------------

    def save_outcome(self, o: Outcome) -> None:
        with self._lock:
            conn = self._get_conn()
            with conn:
                conn.execute(
                    """
                    INSERT INTO simulation_outcomes
                        (id, scenario_id, label, probability, impact, risk,
                         predicted, measured, measured_value, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        label = excluded.label,
                        probability = excluded.probability,
                        impact = excluded.impact,
                        risk = excluded.risk,
                        predicted = excluded.predicted,
                        measured = excluded.measured,
                        measured_value = excluded.measured_value
                    """,
                    (
                        o.id,
                        o.scenario_id,
                        o.label,
                        o.probability,
                        o.impact,
                        o.risk,
                        1 if o.predicted else 0,
                        1 if o.measured else 0,
                        o.measured_value,
                        o.created_at,
                    ),
                )

    def get_outcome(self, oid: str) -> Optional[Outcome]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM simulation_outcomes WHERE id = ?", (oid,)
            ).fetchone()
            return self._outcome_from_row(row) if row is not None else None

    @staticmethod
    def _outcome_from_row(row: sqlite3.Row) -> Outcome:
        return Outcome(
            id=row["id"],
            scenario_id=row["scenario_id"],
            label=row["label"],
            probability=row["probability"],
            impact=row["impact"],
            risk=row["risk"],
            predicted=bool(row["predicted"]),
            measured=bool(row["measured"]),
            measured_value=row["measured_value"],
            created_at=row["created_at"],
        )

    def list_outcomes(
        self,
        scenario_id: str,
        predicted: Optional[bool] = None,
        measured: Optional[bool] = None,
    ) -> List[Outcome]:
        clauses = ["scenario_id = ?"]
        params: List[Any] = [scenario_id]
        if predicted is not None:
            clauses.append("predicted = ?")
            params.append(1 if predicted else 0)
        if measured is not None:
            clauses.append("measured = ?")
            params.append(1 if measured else 0)
        sql = (
            "SELECT * FROM simulation_outcomes WHERE "
            + " AND ".join(clauses)
            + " ORDER BY created_at ASC"
        )
        with self._lock:
            rows = self._get_conn().execute(sql, params).fetchall()
        return [self._outcome_from_row(r) for r in rows]

    def delete_outcome(self, oid: str) -> bool:
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    "DELETE FROM simulation_outcomes WHERE id = ?", (oid,)
                )
                return cur.rowcount > 0

    # -- Runs ----------------------------------------------------------------

    def save_run(self, run: SimulationRun) -> None:
        with self._lock:
            conn = self._get_conn()
            with conn:
                conn.execute(
                    """
                    INSERT INTO simulation_runs
                        (id, scenario_id, status, started_at, ended_at, results)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        status = excluded.status,
                        started_at = excluded.started_at,
                        ended_at = excluded.ended_at,
                        results = excluded.results
                    """,
                    (
                        run.id,
                        run.scenario_id,
                        run.status,
                        run.started_at,
                        run.ended_at,
                        self._json(run.results),
                    ),
                )

    def get_run(self, rid: str) -> Optional[SimulationRun]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM simulation_runs WHERE id = ?", (rid,)
            ).fetchone()
            return self._run_from_row(row) if row is not None else None

    @staticmethod
    def _run_from_row(row: sqlite3.Row) -> SimulationRun:
        return SimulationRun(
            id=row["id"],
            scenario_id=row["scenario_id"],
            status=row["status"],
            started_at=row["started_at"],
            ended_at=row["ended_at"],
            results=SimulationStorage._parse_json(row["results"]),
        )

    def list_runs(
        self,
        scenario_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[SimulationRun]:
        clauses: List[str] = []
        params: List[Any] = []
        if scenario_id is not None:
            clauses.append("scenario_id = ?")
            params.append(scenario_id)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT * FROM simulation_runs{where} ORDER BY started_at DESC"
        with self._lock:
            rows = self._get_conn().execute(sql, params).fetchall()
        return [self._run_from_row(r) for r in rows]

    def count_runs(self, scenario_id: Optional[str] = None) -> int:
        with self._lock:
            conn = self._get_conn()
            if scenario_id is not None:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM simulation_runs WHERE scenario_id = ?",
                    (scenario_id,),
                ).fetchone()
            else:
                row = conn.execute("SELECT COUNT(*) AS c FROM simulation_runs").fetchone()
            return int(row["c"]) if row else 0

    def delete_run(self, rid: str) -> bool:
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    "DELETE FROM simulation_runs WHERE id = ?", (rid,)
                )
                return cur.rowcount > 0

    # -- Reports -------------------------------------------------------------

    def save_report(self, report: SimulationReport) -> None:
        with self._lock:
            conn = self._get_conn()
            with conn:
                conn.execute(
                    """
                    INSERT INTO simulation_reports
                        (id, scenario_id, title, report_type, content, generated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report.id,
                        report.scenario_id,
                        report.title,
                        report.report_type,
                        self._json(report.content),
                        report.generated_at,
                    ),
                )

    def get_report(self, rid: str) -> Optional[SimulationReport]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM simulation_reports WHERE id = ?", (rid,)
            ).fetchone()
            return self._report_from_row(row) if row is not None else None

    @staticmethod
    def _report_from_row(row: sqlite3.Row) -> SimulationReport:
        return SimulationReport(
            id=row["id"],
            scenario_id=row["scenario_id"],
            title=row["title"],
            report_type=row["report_type"],
            content=SimulationStorage._parse_json(row["content"]),
            generated_at=row["generated_at"],
        )

    def list_reports(
        self,
        scenario_id: Optional[str] = None,
        report_type: Optional[str] = None,
        limit: int = 50,
    ) -> List[SimulationReport]:
        clauses: List[str] = []
        params: List[Any] = []
        if scenario_id is not None:
            clauses.append("scenario_id = ?")
            params.append(scenario_id)
        if report_type is not None:
            clauses.append("report_type = ?")
            params.append(report_type)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(max(1, min(int(limit), 500)))
        sql = (
            f"SELECT * FROM simulation_reports{where} "
            "ORDER BY generated_at DESC LIMIT ?"
        )
        with self._lock:
            rows = self._get_conn().execute(sql, params).fetchall()
        return [self._report_from_row(r) for r in rows]

    def delete_report(self, rid: str) -> bool:
        with self._lock:
            conn = self._get_conn()
            with conn:
                cur = conn.execute(
                    "DELETE FROM simulation_reports WHERE id = ?", (rid,)
                )
                return cur.rowcount > 0

    # -- Stats ---------------------------------------------------------------

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            scenarios = conn.execute(
                "SELECT COUNT(*) AS c FROM simulation_scenarios"
            ).fetchone()["c"]
            outcomes = conn.execute(
                "SELECT COUNT(*) AS c FROM simulation_outcomes"
            ).fetchone()["c"]
            runs = conn.execute(
                "SELECT COUNT(*) AS c FROM simulation_runs"
            ).fetchone()["c"]
            reports = conn.execute(
                "SELECT COUNT(*) AS c FROM simulation_reports"
            ).fetchone()["c"]
            predicted_outcomes = conn.execute(
                "SELECT COUNT(*) AS c FROM simulation_outcomes WHERE predicted = 1"
            ).fetchone()["c"]
            measured_outcomes = conn.execute(
                "SELECT COUNT(*) AS c FROM simulation_outcomes WHERE measured = 1"
            ).fetchone()["c"]
        return {
            "scenarios": int(scenarios),
            "outcomes": int(outcomes),
            "runs": int(runs),
            "reports": int(reports),
            "predicted_outcomes": int(predicted_outcomes),
            "measured_outcomes": int(measured_outcomes),
            "db_path": str(self.db_path),
        }
