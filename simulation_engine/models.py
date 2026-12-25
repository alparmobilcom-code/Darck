"""
DARCK NEURAL CORE — Simulation Engine data models & config (Phase 14)

Simulation environment for modeling scenarios, plans and potential outcomes.
All outcomes are hypothetical projections; measured results are kept strictly
separate from empirically measured data. No external operations are ever
executed by a simulation run.

Schema (3NF, SQLite):

simulation_scenarios
  id TEXT PRIMARY KEY, name TEXT, description TEXT, conditions TEXT (JSON),
  variables TEXT (JSON), created_at TEXT, status TEXT (draft|running|paused|stopped|completed)

simulation_outcomes
  id TEXT PRIMARY KEY, scenario_id TEXT FK -> simulation_scenarios(id),
  label TEXT, probability REAL, impact REAL, risk REAL,
  predicted INTEGER (0/1), measured INTEGER (0/1), measured_value REAL, created_at TEXT

simulation_runs
  id TEXT PRIMARY KEY, scenario_id TEXT FK -> simulation_scenarios(id),
  status TEXT (running|paused|stopped|completed), started_at TEXT,
  ended_at TEXT, results TEXT (JSON)

simulation_reports
  id TEXT PRIMARY KEY, scenario_id TEXT FK -> simulation_scenarios(id),
  title TEXT, report_type TEXT, content TEXT (JSON), generated_at TEXT
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class ScenarioStatus(str, Enum):
    DRAFT = "draft"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    COMPLETED = "completed"


class RunStatus(str, Enum):
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    COMPLETED = "completed"


class ReportType(str, Enum):
    SCENARIO = "scenario"
    COMPARISON = "comparison"
    RISK = "risk"


# --- Validation -----------------------------------------------------------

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


# --- Data models ----------------------------------------------------------

@dataclass
class SimulationConfig:
    """Runtime configuration for Phase 14 Simulation Engine."""

    db_path: str = "data/simulation_engine.db"
    workspace_dir: str = "data/simulation_workspace"
    backup_dir: str = "data/backups/simulation_engine"
    config_file: str = "config/simulation_engine.json"

    # Resource limits tuned for Windows 10/11 with 4 GB RAM.
    max_scenarios: int = 5000
    max_outcomes_per_scenario: int = 200
    max_runs_per_scenario: int = 500
    max_reports_per_scenario: int = 200
    max_json_bytes: int = 64 * 1024  # 64 KB cap on JSON payloads (conditions/variables/results)
    busy_timeout_ms: int = 5000

    base_dir: str = field(default_factory=lambda: str(Path(__file__).resolve().parent.parent))

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_workspace_dir(self) -> Path:
        p = Path(self.workspace_dir)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_backup_dir(self) -> Path:
        p = Path(self.backup_dir)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.max_scenarios < 1 or self.max_scenarios > 50000:
            raise ValueError("max_scenarios must be between 1 and 50000.")
        if self.max_outcomes_per_scenario < 1 or self.max_outcomes_per_scenario > 5000:
            raise ValueError("max_outcomes_per_scenario must be between 1 and 5000.")
        if self.max_runs_per_scenario < 1 or self.max_runs_per_scenario > 5000:
            raise ValueError("max_runs_per_scenario must be between 1 and 5000.")
        if self.max_reports_per_scenario < 1 or self.max_reports_per_scenario > 2000:
            raise ValueError("max_reports_per_scenario must be between 1 and 2000.")
        if self.max_json_bytes < 1024 or self.max_json_bytes > 4 * 1024 * 1024:
            raise ValueError("max_json_bytes must be between 1 KB and 4 MB.")
        if self.busy_timeout_ms < 1000 or self.busy_timeout_ms > 30000:
            raise ValueError("busy_timeout_ms must be between 1000 and 30000.")

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["resolved_db_path"] = str(self.resolved_db_path())
        data["resolved_workspace_dir"] = str(self.resolved_workspace_dir())
        data["resolved_backup_dir"] = str(self.resolved_backup_dir())
        return data


def load_simulation_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
) -> SimulationConfig:
    """Load Simulation Engine config from JSON (if present) and validate it."""
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = SimulationConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.is_file():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Simulation Engine config {target} must be a JSON object.")
        allowed = set(SimulationConfig.__dataclass_fields__.keys())
        for key, value in payload.items():
            if key in allowed and key != "base_dir":
                setattr(cfg, key, value)
        cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_simulation_config(
    cfg: SimulationConfig, config_path: Optional[Path | str] = None
) -> Path:
    """Validate and atomically write Simulation Engine configuration JSON."""
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


@dataclass
class Scenario:
    id: str
    name: str
    description: str = ""
    conditions: Dict[str, Any] = field(default_factory=dict)
    variables: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now_iso)
    status: str = ScenarioStatus.DRAFT.value

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Outcome:
    id: str
    scenario_id: str
    label: str
    probability: float
    impact: float
    risk: float
    predicted: bool = True
    measured: bool = False
    measured_value: Optional[float] = None
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SimulationRun:
    id: str
    scenario_id: str
    status: str = RunStatus.RUNNING.value
    started_at: str = field(default_factory=utc_now_iso)
    ended_at: Optional[str] = None
    results: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SimulationReport:
    id: str
    scenario_id: str
    title: str
    report_type: str
    content: Dict[str, Any] = field(default_factory=dict)
    generated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


__all__ = [
    "utc_now_iso",
    "ScenarioStatus",
    "RunStatus",
    "ReportType",
    "SimulationConfig",
    "load_simulation_config",
    "save_simulation_config",
    "Scenario",
    "Outcome",
    "SimulationRun",
    "SimulationReport",
    "_clamp_0_1",
    "_validate_non_empty_string",
]
