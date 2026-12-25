"""
DARCK NEURAL CORE — Simulation Engine service (Phase 14)

Simulation environment for modeling scenarios, plans and potential outcomes.

Core invariants:
  * A simulation run performs NO actual external operations. All projected
    outcomes are hypothetical (``predicted=True``) and are kept strictly
    separate from empirically measured data (``measured=True``).
  * All mutating operations are serialized with a re-entrant lock.
  * Resource limits (max scenarios/outcomes/runs/reports, JSON byte caps)
    keep memory bounded on Windows with 4 GB RAM.
"""

from __future__ import annotations

import functools
import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core.event_bus import EventBus
from core.logging_system import StructuredLogger

from .models import (
    ReportType,
    RunStatus,
    SimulationConfig,
    SimulationReport,
    SimulationRun,
    Scenario,
    ScenarioStatus,
    Outcome,
    _clamp_0_1,
    _validate_non_empty_string,
    utc_now_iso,
)
from .storage import SimulationStorage


def _serialized(method):
    """Serialize mutating service operations with the re-entrant service lock."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper


class SimulationEngineService:
    """Simulation environment: scenario modeling, outcome comparison, risk analysis."""

    def __init__(
        self,
        base_dir: str,
        oracle: Optional[Any] = None,
        logger: Optional[StructuredLogger] = None,
        event_bus: Optional[EventBus] = None,
        config: Optional[SimulationConfig] = None,
        storage: Optional[SimulationStorage] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.config = config or SimulationConfig()
        self.config.validate()
        self.workspace_dir = self.config.resolved_workspace_dir()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.storage = storage if storage is not None else SimulationStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.oracle = oracle
        self.logger = logger
        self.event_bus = event_bus

    # -- Logging / events ----------------------------------------------------

    def _log(self, level: str, message: str, error: Optional[BaseException] = None, **ctx: Any) -> None:
        if self.logger is not None:
            self.logger.log(level, "simulation_engine", message, context=ctx, error=error)

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        if self.event_bus is not None:
            try:
                self.event_bus.publish(topic, payload, source="simulation_engine")
            except Exception:
                pass

    def close(self) -> None:
        if self._owns_storage:
            self.storage.close()

    # -- Status --------------------------------------------------------------

    def status(self) -> Dict[str, Any]:
        stats = self.storage.stats()
        return {
            "ok": True,
            "phase": "14",
            "display_name": "DARCK Ascension Simulation Engine",
            "category": "simulation",
            "hypothetical_only": True,
            "no_external_operations": True,
            "oracle_integrated": self.oracle is not None,
            "stats": stats,
            "config": self.config.to_public_dict(),
        }

    # -- Scenarios -----------------------------------------------------------

    @_serialized
    def create_scenario(
        self,
        name: str,
        description: str = "",
        conditions: Optional[Dict[str, Any]] = None,
        variables: Optional[Dict[str, Any]] = None,
        actor: str = "operator",
    ) -> Dict[str, Any]:
        """Create a new draft scenario with defined conditions and variables."""
        name = _validate_non_empty_string(name, "name")
        description = str(description or "")
        conditions = dict(conditions or {})
        variables = dict(variables or {})

        if self.storage.count_scenarios() >= self.config.max_scenarios:
            return {
                "ok": False,
                "error": f"Scenario limit reached ({self.config.max_scenarios}). Archive old scenarios first.",
            }

        # Size guard so JSON payloads stay bounded on 4 GB RAM.
        payload_bytes = len(
            json.dumps({"conditions": conditions, "variables": variables}, ensure_ascii=False).encode("utf-8")
        )
        if payload_bytes > self.config.max_json_bytes:
            return {
                "ok": False,
                "error": f"Conditions/variables payload too large ({payload_bytes} bytes > {self.config.max_json_bytes}).",
            }

        sid = str(uuid.uuid4())
        scenario = Scenario(
            id=sid,
            name=name,
            description=description,
            conditions=conditions,
            variables=variables,
            status=ScenarioStatus.DRAFT.value,
        )
        self.storage.save_scenario(scenario)
        self._log("INFO", "scenario_created", scenario_id=sid, actor=actor)
        self._emit("simulation.scenario_created", {"scenario_id": sid, "name": name})
        return {"ok": True, "scenario": scenario.to_dict()}

    def get_scenario(self, sid: str) -> Optional[Dict[str, Any]]:
        s = self.storage.get_scenario(sid)
        return s.to_dict() if s else None

    def list_scenarios(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        return [s.to_dict() for s in self.storage.list_scenarios(status=status)]

    @_serialized
    def update_scenario(
        self,
        sid: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        conditions: Optional[Dict[str, Any]] = None,
        variables: Optional[Dict[str, Any]] = None,
        actor: str = "operator",
    ) -> Dict[str, Any]:
        s = self.storage.get_scenario(sid)
        if s is None:
            return {"ok": False, "error": "Scenario not found."}
        if name is not None:
            s.name = _validate_non_empty_string(name, "name")
        if description is not None:
            s.description = str(description)
        if conditions is not None:
            s.conditions = dict(conditions)
        if variables is not None:
            s.variables = dict(variables)
        payload_bytes = len(
            json.dumps({"conditions": s.conditions, "variables": s.variables}, ensure_ascii=False).encode("utf-8")
        )
        if payload_bytes > self.config.max_json_bytes:
            return {
                "ok": False,
                "error": f"Conditions/variables payload too large ({payload_bytes} bytes > {self.config.max_json_bytes}).",
            }
        self.storage.save_scenario(s)
        self._log("INFO", "scenario_updated", scenario_id=sid, actor=actor)
        return {"ok": True, "scenario": s.to_dict()}

    @_serialized
    def delete_scenario(self, sid: str, actor: str = "operator") -> Dict[str, Any]:
        ok = self.storage.delete_scenario(sid)
        if ok:
            self._log("INFO", "scenario_deleted", scenario_id=sid, actor=actor)
            self._emit("simulation.scenario_deleted", {"scenario_id": sid})
        return {"ok": ok}

    # -- Outcomes ------------------------------------------------------------

    @_serialized
    def add_outcome(
        self,
        scenario_id: str,
        label: str,
        probability: float,
        impact: float,
        risk: float,
        predicted: bool = True,
        actor: str = "operator",
    ) -> Dict[str, Any]:
        """Add a hypothetical (predicted) or measured outcome to a scenario."""
        s = self.storage.get_scenario(scenario_id)
        if s is None:
            return {"ok": False, "error": "Scenario not found."}

        label = _validate_non_empty_string(label, "label")
        probability = _clamp_0_1(probability, "probability")
        impact = _clamp_0_1(impact, "impact")
        risk = _clamp_0_1(risk, "risk")

        existing = self.storage.list_outcomes(scenario_id)
        if len(existing) >= self.config.max_outcomes_per_scenario:
            return {
                "ok": False,
                "error": f"Outcome limit reached for scenario ({self.config.max_outcomes_per_scenario}).",
            }

        oid = str(uuid.uuid4())
        outcome = Outcome(
            id=oid,
            scenario_id=scenario_id,
            label=label,
            probability=probability,
            impact=impact,
            risk=risk,
            predicted=bool(predicted),
            measured=False,
            measured_value=None,
        )
        self.storage.save_outcome(outcome)
        self._log("INFO", "outcome_added", scenario_id=scenario_id, outcome_id=oid, actor=actor)
        self._emit(
            "simulation.outcome_added",
            {"scenario_id": scenario_id, "outcome_id": oid, "predicted": bool(predicted)},
        )
        return {"ok": True, "outcome": outcome.to_dict()}

    def get_outcome(self, oid: str) -> Optional[Dict[str, Any]]:
        o = self.storage.get_outcome(oid)
        return o.to_dict() if o else None

    def list_outcomes(
        self,
        scenario_id: str,
        predicted: Optional[bool] = None,
        measured: Optional[bool] = None,
    ) -> List[Dict[str, Any]]:
        return [o.to_dict() for o in self.storage.list_outcomes(scenario_id, predicted=predicted, measured=measured)]

    @_serialized
    def record_measurement(self, outcome_id: str, value: float, actor: str = "operator") -> Dict[str, Any]:
        """Record an empirically measured value for an outcome (kept separate from predictions)."""
        try:
            fvalue = float(value)
        except (TypeError, ValueError) as exc:
            return {"ok": False, "error": "Measurement value must be a number."}
        outcome = self.storage.get_outcome(outcome_id)
        if outcome is None:
            return {"ok": False, "error": "Outcome not found."}
        outcome.measured = True
        outcome.measured_value = fvalue
        self.storage.save_outcome(outcome)
        self._log("INFO", "measurement_recorded", outcome_id=outcome_id, value=fvalue, actor=actor)
        self._emit(
            "simulation.measurement_recorded",
            {"outcome_id": outcome_id, "measured_value": fvalue},
        )
        return {"ok": True, "outcome": outcome.to_dict()}

    @_serialized
    def delete_outcome(self, oid: str, actor: str = "operator") -> Dict[str, Any]:
        ok = self.storage.delete_outcome(oid)
        if ok:
            self._log("INFO", "outcome_deleted", outcome_id=oid, actor=actor)
        return {"ok": ok}

    # -- Comparison ----------------------------------------------------------

    def compare_outcomes(self, scenario_id: str) -> Dict[str, Any]:
        """Compare multiple potential outcomes, ranked by expected value minus risk."""
        s = self.storage.get_scenario(scenario_id)
        if s is None:
            return {"ok": False, "error": "Scenario not found."}
        outs = self.storage.list_outcomes(scenario_id)
        # Expected value = probability * impact; score = expected value - risk.
        ranked = sorted(
            outs,
            key=lambda o: (o.probability * o.impact) - o.risk,
            reverse=True,
        )
        predicted = [o for o in outs if o.predicted and not o.measured]
        measured = [o for o in outs if o.measured]
        return {
            "ok": True,
            "scenario_id": scenario_id,
            "scenario": s.to_dict(),
            "ranked": [o.to_dict() for o in ranked],
            "best": ranked[0].to_dict() if ranked else None,
            "predicted_count": len(predicted),
            "measured_count": len(measured),
            "note": "Ranking is based on hypothetical projections only; no real operations executed.",
        }

    # -- Risk analysis -------------------------------------------------------

    def analyze_risk(self, scenario_id: str) -> Dict[str, Any]:
        """Aggregate risk projection and flag high-risk outcomes."""
        s = self.storage.get_scenario(scenario_id)
        if s is None:
            return {"ok": False, "error": "Scenario not found."}
        outs = self.storage.list_outcomes(scenario_id)
        total_risk = sum(o.risk * o.probability for o in outs if o.predicted and not o.measured)
        high_risk = [o for o in outs if o.predicted and not o.measured and o.risk >= 0.7]
        measured_high = [
            o for o in outs if o.measured and o.measured_value is not None and o.measured_value >= 0.7
        ]
        return {
            "ok": True,
            "scenario_id": scenario_id,
            "scenario": s.to_dict(),
            "aggregate_predicted_risk": round(total_risk, 4),
            "outcome_count": len(outs),
            "predicted_count": sum(1 for o in outs if o.predicted and not o.measured),
            "measured_count": sum(1 for o in outs if o.measured),
            "high_risk_predicted": [o.to_dict() for o in high_risk],
            "high_values_measured": [o.to_dict() for o in measured_high],
            "note": "Risk figures are hypothetical projections; measured values are separate empirical data.",
        }

    # -- Run lifecycle -------------------------------------------------------

    @_serialized
    def start_run(self, scenario_id: str, actor: str = "operator") -> Dict[str, Any]:
        """Start a simulation run. No external operations are executed."""
        s = self.storage.get_scenario(scenario_id)
        if s is None:
            return {"ok": False, "error": "Scenario not found."}

        existing_active = [
            r for r in self.storage.list_runs(scenario_id)
            if r.status in (RunStatus.RUNNING.value, RunStatus.PAUSED.value)
        ]
        if existing_active:
            return {
                "ok": False,
                "error": "A run is already running or paused for this scenario. Stop or complete it first.",
            }

        if self.storage.count_runs(scenario_id) >= self.config.max_runs_per_scenario:
            return {
                "ok": False,
                "error": f"Run limit reached for scenario ({self.config.max_runs_per_scenario}).",
            }

        run = SimulationRun(id=str(uuid.uuid4()), scenario_id=scenario_id, status=RunStatus.RUNNING.value)
        # Project predicted outcomes into the run results (hypothetical only).
        outcomes = self.storage.list_outcomes(scenario_id)
        run.results = {
            "predicted_outcomes": [o.to_dict() for o in outcomes if o.predicted and not o.measured],
            "measured_outcomes": [o.to_dict() for o in outcomes if o.measured],
            "measured": False,
            "note": "Simulated projection only; no real external actions performed.",
        }
        self.storage.save_run(run)
        # Update scenario status to running.
        s.status = ScenarioStatus.RUNNING.value
        self.storage.save_scenario(s)
        self._log("INFO", "run_started", scenario_id=scenario_id, run_id=run.id, actor=actor)
        self._emit("simulation.run_started", {"scenario_id": scenario_id, "run_id": run.id})
        return {"ok": True, "run": run.to_dict()}

    @_serialized
    def pause_run(self, rid: str, actor: str = "operator") -> Dict[str, Any]:
        run = self.storage.get_run(rid)
        if not run:
            return {"ok": False, "error": "Run not found."}
        if run.status != RunStatus.RUNNING.value:
            return {"ok": False, "error": f"Run is not running (status={run.status})."}
        run.status = RunStatus.PAUSED.value
        self.storage.save_run(run)
        s = self.storage.get_scenario(run.scenario_id)
        if s:
            s.status = ScenarioStatus.PAUSED.value
            self.storage.save_scenario(s)
        self._log("INFO", "run_paused", run_id=rid, actor=actor)
        self._emit("simulation.run_paused", {"run_id": rid, "scenario_id": run.scenario_id})
        return {"ok": True, "run": run.to_dict()}

    @_serialized
    def stop_run(self, rid: str, actor: str = "operator") -> Dict[str, Any]:
        run = self.storage.get_run(rid)
        if not run:
            return {"ok": False, "error": "Run not found."}
        if run.status not in (RunStatus.RUNNING.value, RunStatus.PAUSED.value):
            return {"ok": False, "error": f"Run cannot be stopped (status={run.status})."}
        run.status = RunStatus.STOPPED.value
        run.ended_at = utc_now_iso()
        self.storage.save_run(run)
        s = self.storage.get_scenario(run.scenario_id)
        if s:
            s.status = ScenarioStatus.STOPPED.value
            self.storage.save_scenario(s)
        self._log("INFO", "run_stopped", run_id=rid, actor=actor)
        self._emit("simulation.run_stopped", {"run_id": rid, "scenario_id": run.scenario_id})
        return {"ok": True, "run": run.to_dict()}

    @_serialized
    def complete_run(self, rid: str, actor: str = "operator") -> Dict[str, Any]:
        run = self.storage.get_run(rid)
        if not run:
            return {"ok": False, "error": "Run not found."}
        if run.status not in (
            RunStatus.RUNNING.value,
            RunStatus.PAUSED.value,
            RunStatus.STOPPED.value,
        ):
            return {"ok": False, "error": f"Run cannot be completed (status={run.status})."}
        run.status = RunStatus.COMPLETED.value
        run.ended_at = utc_now_iso()
        self.storage.save_run(run)
        s = self.storage.get_scenario(run.scenario_id)
        if s:
            s.status = ScenarioStatus.COMPLETED.value
            self.storage.save_scenario(s)
        self._log("INFO", "run_completed", run_id=rid, actor=actor)
        self._emit("simulation.run_completed", {"run_id": rid, "scenario_id": run.scenario_id})
        return {"ok": True, "run": run.to_dict()}

    def get_run(self, rid: str) -> Optional[Dict[str, Any]]:
        run = self.storage.get_run(rid)
        return run.to_dict() if run else None

    def history(
        self,
        scenario_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        return [r.to_dict() for r in self.storage.list_runs(scenario_id=scenario_id, status=status)]

    # -- Reports -------------------------------------------------------------

    def generate_report(
        self,
        scenario_id: str,
        title: str,
        report_type: str,
        actor: str = "operator",
    ) -> Dict[str, Any]:
        """Generate a simulation report (scenario / comparison / risk)."""
        s = self.storage.get_scenario(scenario_id)
        if s is None:
            return {"ok": False, "error": "Scenario not found."}
        report_type = str(report_type or "scenario")
        if report_type not in (rt.value for rt in ReportType):
            return {"ok": False, "error": f"Invalid report type '{report_type}'. Use scenario, comparison or risk."}
        title = _validate_non_empty_string(title, "title")

        existing = self.storage.list_reports(scenario_id=scenario_id)
        if len(existing) >= self.config.max_reports_per_scenario:
            return {
                "ok": False,
                "error": f"Report limit reached for scenario ({self.config.max_reports_per_scenario}).",
            }

        if report_type == "comparison":
            content = self.compare_outcomes(scenario_id)
        elif report_type == "risk":
            content = self.analyze_risk(scenario_id)
        else:
            content = {
                "scenario": s.to_dict(),
                "outcomes": self.list_outcomes(scenario_id),
                "runs": self.history(scenario_id),
            }

        report = SimulationReport(
            id=str(uuid.uuid4()),
            scenario_id=scenario_id,
            title=title,
            report_type=report_type,
            content=content,
        )
        self.storage.save_report(report)
        self._log(
            "INFO",
            "report_generated",
            scenario_id=scenario_id,
            report_id=report.id,
            report_type=report_type,
            actor=actor,
        )
        self._emit(
            "simulation.report_generated",
            {"scenario_id": scenario_id, "report_id": report.id, "report_type": report_type},
        )
        return {"ok": True, "report": report.to_dict()}

    def get_report(self, rid: str) -> Optional[Dict[str, Any]]:
        r = self.storage.get_report(rid)
        return r.to_dict() if r else None

    def list_reports(
        self,
        scenario_id: Optional[str] = None,
        report_type: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        return [r.to_dict() for r in self.storage.list_reports(scenario_id=scenario_id, report_type=report_type, limit=limit)]

    @_serialized
    def delete_report(self, rid: str, actor: str = "operator") -> Dict[str, Any]:
        ok = self.storage.delete_report(rid)
        if ok:
            self._log("INFO", "report_deleted", report_id=rid, actor=actor)
        return {"ok": ok}

    # -- Oracle integration --------------------------------------------------

    def oracle_consult(self, scenario_id: str, question: str, actor: str = "operator") -> Dict[str, Any]:
        """Consult the Oracle Engine for decision support on a scenario (read-only, no external effects)."""
        if self.oracle is None:
            return {"ok": False, "error": "Oracle Engine module is not available."}
        s = self.storage.get_scenario(scenario_id)
        if s is None:
            return {"ok": False, "error": "Scenario not found."}
        if not question or not str(question).strip():
            return {"ok": False, "error": "Question is required."}
        try:
            result = self.oracle.analyze(
                str(question),
                max_attempts=None,
                include_context=True,
                actor=actor,
            )
        except Exception as exc:  # pragma: no cover - defensive
            self._log("ERROR", "oracle_consult_failed", scenario_id=scenario_id, error=exc)
            return {"ok": False, "error": f"Oracle analysis failed: {type(exc).__name__}"}
        self._log("INFO", "oracle_consulted", scenario_id=scenario_id, actor=actor)
        self._emit("simulation.oracle_consulted", {"scenario_id": scenario_id})
        return {
            "ok": True,
            "scenario_id": scenario_id,
            "scenario": s.to_dict(),
            "oracle": result,
            "note": "Oracle input is advisory only; simulation outcomes remain hypothetical.",
        }
