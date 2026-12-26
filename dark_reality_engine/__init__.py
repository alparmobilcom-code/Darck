"""DARCK NEURAL CORE - Dark Reality Engine (Phase 07-08)

Expands simulation_engine with what-if scenario modeling and
expected-vs-actual comparison. All projections are hypothetical
(measured=False by default); measured values are empirical and kept
separate. Read-only-by-default with no external operations.
Memory-bounded for Windows with 4 GB RAM.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import sqlite3

from core.event_bus import EventBus
from core.logging_system import StructuredLogger

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth


UTC = timezone.utc


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _clamp_0_1(value: float, field_name: str) -> float:
    try:
        f = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a number between 0 and 1.") from exc
    if not 0.0 <= f <= 1.0:
        raise ValueError(f"{field_name} must be between 0 and 1, got {f}.")
    return f


def _validate_non_empty_string(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")
    return value.strip()


@dataclass
class RealityConfig:
    config_file: str = "config/dark_reality_engine.json"
    db_path: str = "data/dark_reality_engine.db"
    max_what_if_scenarios: int = 5000
    max_comparisons_per_scenario: int = 200
    max_json_bytes: int = 65536
    busy_timeout_ms: int = 5000
    expected_vs_actual_enabled: bool = True
    what_if_enabled: bool = True
    memory_limit_mb: int = 4096
    base_dir: str = ""

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.max_what_if_scenarios < 1 or self.max_what_if_scenarios > 50000:
            raise ValueError("max_what_if_scenarios must be between 1 and 50000.")
        if self.max_comparisons_per_scenario < 1 or self.max_comparisons_per_scenario > 5000:
            raise ValueError("max_comparisons_per_scenario must be between 1 and 5000.")
        if self.max_json_bytes < 1024 or self.max_json_bytes > 4 * 1024 * 1024:
            raise ValueError("max_json_bytes must be between 1 KB and 4 MB.")
        if self.busy_timeout_ms < 1000 or self.busy_timeout_ms > 30000:
            raise ValueError("busy_timeout_ms must be between 1000 and 30000.")
        if self.memory_limit_mb < 512 or self.memory_limit_mb > 32768:
            raise ValueError("memory_limit_mb must be between 512 and 32768.")

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "config_file": self.config_file,
            "db_path": self.db_path,
            "max_what_if_scenarios": self.max_what_if_scenarios,
            "max_comparisons_per_scenario": self.max_comparisons_per_scenario,
            "max_json_bytes": self.max_json_bytes,
            "busy_timeout_ms": self.busy_timeout_ms,
            "expected_vs_actual_enabled": self.expected_vs_actual_enabled,
            "what_if_enabled": self.what_if_enabled,
            "memory_limit_mb": self.memory_limit_mb,
        }


def load_reality_config(config_path=None, base_dir=None) -> RealityConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = RealityConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.is_file():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            allowed = set(RealityConfig.__dataclass_fields__.keys())
            for key, value in payload.items():
                if key in allowed and key != "base_dir":
                    setattr(cfg, key, value)
            cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_reality_config(cfg: RealityConfig, config_path=None) -> Path:
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


class RealityStorage:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._init_schema()

    def _conn(self) -> sqlite3.Connection:
        if not getattr(self._local, "conn", None):
            conn = sqlite3.connect(str(self.db_path), timeout=10.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(f"PRAGMA busy_timeout={5000}")
            self._local.conn = conn
        return self._local.conn

    def _init_schema(self) -> None:
        conn = self._conn()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS reality_what_if_scenarios (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                base_scenario_id TEXT,
                conditions TEXT NOT NULL DEFAULT '{}',
                variables TEXT NOT NULL DEFAULT '{}',
                hypothetical_changes TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'draft',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_reality_what_if_base ON reality_what_if_scenarios(base_scenario_id);
            CREATE INDEX IF NOT EXISTS idx_reality_what_if_status ON reality_what_if_scenarios(status);

            CREATE TABLE IF NOT EXISTS reality_comparisons (
                id TEXT PRIMARY KEY,
                what_if_scenario_id TEXT NOT NULL,
                expected_value REAL NOT NULL,
                actual_value REAL,
                delta REAL,
                comparison_type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                measured_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_reality_comparisons_wif ON reality_comparisons(what_if_scenario_id);
            CREATE INDEX IF NOT EXISTS idx_reality_comparisons_status ON reality_comparisons(status);

            CREATE TABLE IF NOT EXISTS reality_measurements (
                id TEXT PRIMARY KEY,
                comparison_id TEXT NOT NULL,
                measured_value REAL NOT NULL,
                source TEXT NOT NULL DEFAULT 'empirical',
                recorded_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_reality_measurements_comp ON reality_measurements(comparison_id);
            """
        )
        conn.commit()

    def close(self):
        conn = getattr(self._local, "conn", None)
        if conn:
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:
                pass
            conn.close()
            self._local.conn = None

    # -- What-if scenarios ----------------------------------------------------

    def save_what_if_scenario(self, scenario):
        conn = self._conn()
        now = utc_now_iso()
        conn.execute(
            """INSERT OR REPLACE INTO reality_what_if_scenarios
            (id, name, description, base_scenario_id, conditions, variables,
             hypothetical_changes, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?,
             COALESCE((SELECT created_at FROM reality_what_if_scenarios WHERE id = ?), ?), ?)""",
            (
                scenario.scenario_id,
                scenario.name,
                scenario.description,
                scenario.base_scenario_id,
                json.dumps(scenario.conditions),
                json.dumps(scenario.variables),
                json.dumps(scenario.hypothetical_changes),
                scenario.status,
                scenario.scenario_id,
                now,
                now,
            ),
        )
        conn.commit()

    def get_what_if_scenario(self, scenario_id: str):
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM reality_what_if_scenarios WHERE id = ?", (scenario_id,)
        ).fetchone()
        if row is None:
            return None
        return {
            "scenario_id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "base_scenario_id": row["base_scenario_id"],
            "conditions": json.loads(row["conditions"] or "{}"),
            "variables": json.loads(row["variables"] or "{}"),
            "hypothetical_changes": json.loads(row["hypothetical_changes"] or "{}"),
            "status": row["status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_what_if_scenarios(self, limit=50, status=None):
        conn = self._conn()
        if status:
            rows = conn.execute(
                "SELECT * FROM reality_what_if_scenarios WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM reality_what_if_scenarios ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "scenario_id": r["id"],
                "name": r["name"],
                "base_scenario_id": r["base_scenario_id"],
                "status": r["status"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def count_what_if_scenarios(self) -> int:
        conn = self._conn()
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM reality_what_if_scenarios"
        ).fetchone()
        return row["n"]

    # -- Comparisons ----------------------------------------------------------

    def save_comparison(self, comparison):
        conn = self._conn()
        now = utc_now_iso()
        conn.execute(
            """INSERT OR REPLACE INTO reality_comparisons
            (id, what_if_scenario_id, expected_value, actual_value, delta,
             comparison_type, status, measured_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?,
             COALESCE((SELECT measured_at FROM reality_comparisons WHERE id = ?), ?),
             COALESCE((SELECT created_at FROM reality_comparisons WHERE id = ?), ?), ?)""",
            (
                comparison.comparison_id,
                comparison.what_if_scenario_id,
                comparison.expected_value,
                comparison.actual_value,
                comparison.delta,
                comparison.comparison_type,
                comparison.status,
                comparison.comparison_id,
                now,
                comparison.comparison_id,
                now,
                now,
            ),
        )
        conn.commit()

    def get_comparison(self, comparison_id: str):
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM reality_comparisons WHERE id = ?", (comparison_id,)
        ).fetchone()
        if row is None:
            return None
        return {
            "comparison_id": row["id"],
            "what_if_scenario_id": row["what_if_scenario_id"],
            "expected_value": row["expected_value"],
            "actual_value": row["actual_value"],
            "delta": row["delta"],
            "comparison_type": row["comparison_type"],
            "status": row["status"],
            "measured_at": row["measured_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_comparisons(self, what_if_scenario_id: str, limit=50):
        conn = self._conn()
        rows = conn.execute(
            "SELECT * FROM reality_comparisons WHERE what_if_scenario_id = ? ORDER BY created_at DESC LIMIT ?",
            (what_if_scenario_id, limit),
        ).fetchall()
        return [
            {
                "comparison_id": r["id"],
                "expected_value": r["expected_value"],
                "actual_value": r["actual_value"],
                "delta": r["delta"],
                "comparison_type": r["comparison_type"],
                "status": r["status"],
                "measured_at": r["measured_at"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def count_comparisons(self, what_if_scenario_id: str) -> int:
        conn = self._conn()
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM reality_comparisons WHERE what_if_scenario_id = ?",
            (what_if_scenario_id,),
        ).fetchone()
        return row["n"]

    # -- Measurements ---------------------------------------------------------

    def save_measurement(self, measurement):
        conn = self._conn()
        conn.execute(
            """INSERT INTO reality_measurements
            (id, comparison_id, measured_value, source, recorded_at)
            VALUES (?, ?, ?, ?, ?)""",
            (
                measurement.measurement_id,
                measurement.comparison_id,
                measurement.measured_value,
                measurement.source,
                utc_now_iso(),
            ),
        )
        conn.commit()

    def list_measurements(self, comparison_id: str, limit=50):
        conn = self._conn()
        rows = conn.execute(
            "SELECT * FROM reality_measurements WHERE comparison_id = ? ORDER BY recorded_at DESC LIMIT ?",
            (comparison_id, limit),
        ).fetchall()
        return [
            {
                "measurement_id": r["id"],
                "measured_value": r["measured_value"],
                "source": r["source"],
                "recorded_at": r["recorded_at"],
            }
            for r in rows
        ]

    def stats(self) -> Dict[str, Any]:
        conn = self._conn()
        scenarios = conn.execute(
            "SELECT COUNT(*) AS n FROM reality_what_if_scenarios"
        ).fetchone()["n"]
        comparisons = conn.execute(
            "SELECT COUNT(*) AS n FROM reality_comparisons"
        ).fetchone()["n"]
        measurements = conn.execute(
            "SELECT COUNT(*) AS n FROM reality_measurements"
        ).fetchone()["n"]
        return {
            "what_if_scenarios": scenarios,
            "comparisons": comparisons,
            "measurements": measurements,
        }


@dataclass
class WhatIfScenario:
    scenario_id: str
    name: str
    description: str = ""
    base_scenario_id: Optional[str] = None
    conditions: Dict[str, Any] = field(default_factory=dict)
    variables: Dict[str, Any] = field(default_factory=dict)
    hypothetical_changes: Dict[str, Any] = field(default_factory=dict)
    status: str = "draft"
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Comparison:
    comparison_id: str
    what_if_scenario_id: str
    expected_value: float
    actual_value: Optional[float] = None
    delta: Optional[float] = None
    comparison_type: str = "expected_vs_actual"
    status: str = "pending"
    measured_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Measurement:
    measurement_id: str
    comparison_id: str
    measured_value: float
    source: str = "empirical"


class RealityService:
    def __init__(
        self,
        base_dir,
        config=None,
        storage=None,
        simulation_engine=None,
        logger=None,
        event_bus=None,
    ):
        self.config = config or load_reality_config(base_dir=base_dir)
        self.config.base_dir = base_dir
        self.config.validate()
        self.base_dir = base_dir
        self.storage = storage or RealityStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.simulation_engine = simulation_engine
        self.logger = logger
        self.event_bus = event_bus
        self._lock = threading.RLock()

    def _log(self, level, msg, **ctx):
        if self.logger:
            self.logger.log(level, "dark_reality_engine", msg, context=ctx)

    def _emit(self, topic, payload):
        if self.event_bus:
            try:
                self.event_bus.publish(topic, payload, source="dark_reality_engine")
            except Exception:
                pass

    def close(self):
        if self._owns_storage and self.storage:
            self.storage.close()

    def status(self):
        return {
            "ok": True,
            "phase": "07-08",
            "display_name": "Dark Reality Engine",
            "config": self.config.to_public_dict(),
            "simulation_engine_available": self.simulation_engine is not None,
            "expected_vs_actual_enabled": self.config.expected_vs_actual_enabled,
            "what_if_enabled": self.config.what_if_enabled,
            "stats": self.storage.stats(),
        }

    # -- What-if scenarios ----------------------------------------------------

    def create_what_if_scenario(
        self,
        name: str,
        description: str = "",
        base_scenario_id: Optional[str] = None,
        conditions: Optional[Dict[str, Any]] = None,
        variables: Optional[Dict[str, Any]] = None,
        hypothetical_changes: Optional[Dict[str, Any]] = None,
        actor: str = "operator",
    ) -> Dict[str, Any]:
        """Create a hypothetical what-if scenario. No external operations."""
        if not self.config.what_if_enabled:
            return {"ok": False, "error": "What-if scenarios are disabled."}
        name = _validate_non_empty_string(name, "name")
        description = str(description or "")
        conditions = dict(conditions or {})
        variables = dict(variables or {})
        hypothetical_changes = dict(hypothetical_changes or {})

        if self.storage.count_what_if_scenarios() >= self.config.max_what_if_scenarios:
            return {
                "ok": False,
                "error": f"What-if scenario limit reached ({self.config.max_what_if_scenarios}).",
            }

        payload_bytes = len(
            json.dumps(
                {"conditions": conditions, "variables": variables, "hypothetical_changes": hypothetical_changes},
                ensure_ascii=False,
            ).encode("utf-8")
        )
        if payload_bytes > self.config.max_json_bytes:
            return {
                "ok": False,
                "error": f"Payload too large ({payload_bytes} bytes > {self.config.max_json_bytes}).",
            }

        # Validate base scenario if provided.
        if base_scenario_id is not None and self.simulation_engine is not None:
            base = self.simulation_engine.get_scenario(base_scenario_id)
            if base is None:
                return {"ok": False, "error": f"Base scenario {base_scenario_id} not found."}

        scenario = WhatIfScenario(
            scenario_id=str(uuid.uuid4()),
            name=name,
            description=description,
            base_scenario_id=base_scenario_id,
            conditions=conditions,
            variables=variables,
            hypothetical_changes=hypothetical_changes,
        )
        self.storage.save_what_if_scenario(scenario)
        self._log("INFO", "what_if_scenario_created", scenario_id=scenario.scenario_id, actor=actor)
        self._emit(
            "reality.what_if_scenario_created",
            {"scenario_id": scenario.scenario_id, "name": name},
        )
        return {"ok": True, "scenario": scenario.to_dict()}

    def get_what_if_scenario(self, scenario_id: str) -> Dict[str, Any]:
        s = self.storage.get_what_if_scenario(scenario_id)
        if s is None:
            return {"ok": False, "error": f"What-if scenario {scenario_id} not found."}
        return {"ok": True, "scenario": s}

    def list_what_if_scenarios(self, limit=50, status=None):
        return {
            "ok": True,
            "scenarios": self.storage.list_what_if_scenarios(limit=limit, status=status),
        }

    # -- Expected-vs-actual comparison ---------------------------------------

    def create_comparison(
        self,
        what_if_scenario_id: str,
        expected_value: float,
        comparison_type: str = "expected_vs_actual",
        actor: str = "operator",
    ) -> Dict[str, Any]:
        """Create an expected-vs-actual comparison entry."""
        if not self.config.expected_vs_actual_enabled:
            return {"ok": False, "error": "Expected-vs-actual comparison is disabled."}
        try:
            expected_value = _clamp_0_1(expected_value, "expected_value")
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        comparison_type = str(comparison_type or "expected_vs_actual")

        s = self.storage.get_what_if_scenario(what_if_scenario_id)
        if s is None:
            return {"ok": False, "error": f"What-if scenario {what_if_scenario_id} not found."}

        if self.storage.count_comparisons(what_if_scenario_id) >= self.config.max_comparisons_per_scenario:
            return {
                "ok": False,
                "error": f"Comparison limit reached for scenario ({self.config.max_comparisons_per_scenario}).",
            }

        comparison = Comparison(
            comparison_id=str(uuid.uuid4()),
            what_if_scenario_id=what_if_scenario_id,
            expected_value=expected_value,
            comparison_type=comparison_type,
        )
        self.storage.save_comparison(comparison)
        self._log(
            "INFO",
            "comparison_created",
            comparison_id=comparison.comparison_id,
            scenario_id=what_if_scenario_id,
            actor=actor,
        )
        self._emit(
            "reality.comparison_created",
            {"comparison_id": comparison.comparison_id, "scenario_id": what_if_scenario_id},
        )
        return {"ok": True, "comparison": comparison.to_dict()}

    def record_measurement(
        self,
        comparison_id: str,
        measured_value: float,
        source: str = "empirical",
        actor: str = "operator",
    ) -> Dict[str, Any]:
        """Record an empirically measured actual value for a comparison."""
        try:
            fvalue = float(measured_value)
        except (TypeError, ValueError) as exc:
            return {"ok": False, "error": "Measurement value must be a number."}

        comp = self.storage.get_comparison(comparison_id)
        if comp is None:
            return {"ok": False, "error": f"Comparison {comparison_id} not found."}

        delta = round(fvalue - comp["expected_value"], 4)
        self.storage.save_comparison(
            type(
                "C",
                (),
                {
                    "comparison_id": comparison_id,
                    "what_if_scenario_id": comp["what_if_scenario_id"],
                    "expected_value": comp["expected_value"],
                    "actual_value": fvalue,
                    "delta": delta,
                    "comparison_type": comp["comparison_type"],
                    "status": "measured",
                },
            )()
        )
        measurement = Measurement(
            measurement_id=str(uuid.uuid4()),
            comparison_id=comparison_id,
            measured_value=fvalue,
            source=source,
        )
        self.storage.save_measurement(measurement)
        self._log(
            "INFO",
            "measurement_recorded",
            comparison_id=comparison_id,
            measured_value=fvalue,
            actor=actor,
        )
        return {
            "ok": True,
            "comparison_id": comparison_id,
            "expected_value": comp["expected_value"],
            "actual_value": fvalue,
            "delta": delta,
        }

    def get_comparison(self, comparison_id: str) -> Dict[str, Any]:
        c = self.storage.get_comparison(comparison_id)
        if c is None:
            return {"ok": False, "error": f"Comparison {comparison_id} not found."}
        return {"ok": True, "comparison": c}

    def list_comparisons(self, what_if_scenario_id: str, limit=50):
        return {
            "ok": True,
            "comparisons": self.storage.list_comparisons(what_if_scenario_id, limit=limit),
        }

    def compare_expected_vs_actual(self, what_if_scenario_id: str) -> Dict[str, Any]:
        """Aggregate expected-vs-actual comparison for a what-if scenario."""
        s = self.storage.get_what_if_scenario(what_if_scenario_id)
        if s is None:
            return {"ok": False, "error": f"What-if scenario {what_if_scenario_id} not found."}

        comps = self.storage.list_comparisons(what_if_scenario_id)
        measured = [c for c in comps if c["actual_value"] is not None]
        pending = [c for c in comps if c["actual_value"] is None]

        if measured:
            avg_delta = sum(c["delta"] for c in measured if c["delta"] is not None) / len(measured)
            max_abs_delta = max(abs(c["delta"]) for c in measured if c["delta"] is not None)
        else:
            avg_delta = None
            max_abs_delta = None

        return {
            "ok": True,
            "what_if_scenario_id": what_if_scenario_id,
            "total_comparisons": len(comps),
            "measured_count": len(measured),
            "pending_count": len(pending),
            "average_delta": round(avg_delta, 4) if avg_delta is not None else None,
            "max_absolute_delta": round(max_abs_delta, 4) if max_abs_delta is not None else None,
            "comparisons": comps,
            "note": "Expected values are hypothetical projections; actual values are empirical measurements.",
        }


from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth


class DarkRealityEngineModule(BaseModule):
    def __init__(self, config=None, service=None, dependencies=None):
        super().__init__(
            ModuleDescriptor(
                name="dark_reality_engine",
                display_name="Dark Reality Engine",
                category="reality",
                description="Expands simulation_engine with what-if scenario modeling and expected-vs-actual comparison. Hypothetical projections kept separate from empirical measurements.",
                phase="07-08",
                implemented=True,
                dependencies=("structured_logger", "event_bus"),
                critical=False,
            )
        )
        self._config = config
        self._service = service
        self._owns_service = service is None
        self._dependencies = dependencies
        self._active = False

    @property
    def service(self):
        return self._service

    def start(self):
        if self._service is None:
            cfg = self._config or load_reality_config(self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = RealityService(
                base_dir=self.context.config.base_dir,
                config=cfg,
                simulation_engine=deps.get("simulation_engine"),
                logger=self.context.logger,
                event_bus=self.context.event_bus,
            )
            self._owns_service = True
        self._active = True

    def stop(self):
        self._active = False
        if self._service is not None and self._owns_service:
            self._service.close()
            self._service = None

    def health_check(self):
        if not self._active or self._service is None:
            return ModuleHealth(healthy=False, message="inactive")
        try:
            st = self._service.status()
            return ModuleHealth(healthy=bool(st.get("ok")), message="operational", details=st)
        except Exception as exc:
            return ModuleHealth(healthy=False, message=f"status error: {type(exc).__name__}")

    def status_details(self):
        return self._service.status() if self._service is not None else {}
