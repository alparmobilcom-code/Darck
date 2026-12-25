"""
DARCK NEURAL CORE — Automated Tests for the Simulation Engine (Phase 14)

Covers configuration, SQLite storage, the service layer (scenario CRUD, outcome
comparison, risk analysis, run lifecycle, reports, oracle integration), and the
Flask API endpoints. Validates the hypothetical-vs-measured separation invariant.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app import create_app
from core import NeuralCoreEngine, CoreConfig
from simulation_engine.models import (
    RunStatus,
    ScenarioStatus,
    SimulationConfig,
    load_simulation_config,
    save_simulation_config,
)
from simulation_engine.service import SimulationEngineService
from simulation_engine.storage import SimulationStorage


class _FakeOracle:
    """Minimal Oracle Engine stand-in for integration tests."""

    def __init__(self, result=None):
        self.result = result or {"ok": True, "status": "ok", "advice": "proceed"}

    def analyze(self, request, max_attempts=None, include_context=True, actor="user"):
        return dict(self.result, request=request)


def _tmp_service(tmp, oracle=None):
    """Build a service in a temp dir and return (svc, storage) for manual close."""
    cfg = SimulationConfig(base_dir=tmp)
    db_path = Path(tmp) / "simulation_engine.db"
    storage = SimulationStorage(db_path)
    svc = SimulationEngineService(base_dir=tmp, oracle=oracle, config=cfg, storage=storage)
    # Service owns this storage so svc.close() releases the DB connections.
    svc._owns_storage = True
    return svc, storage


class TestSimulationConfig(unittest.TestCase):
    def test_save_load_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "simulation_engine.json"
            cfg = SimulationConfig(base_dir=tmp, max_scenarios=10, max_json_bytes=2048)
            save_simulation_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())

            loaded = load_simulation_config(config_path=cfg_path, base_dir=tmp)
            self.assertEqual(loaded.max_scenarios, 10)
            self.assertEqual(loaded.max_json_bytes, 2048)
            self.assertEqual(loaded.db_path, "data/simulation_engine.db")

    def test_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            SimulationConfig(max_scenarios=0).validate()
        with self.assertRaises(ValueError):
            SimulationConfig(max_json_bytes=100).validate()
        with self.assertRaises(ValueError):
            SimulationConfig(busy_timeout_ms=100).validate()


class TestSimulationStorage(unittest.TestCase):
    def test_scenario_crud(self):
        with tempfile.TemporaryDirectory() as tmp:
            storage = SimulationStorage(Path(tmp) / "simulation_engine.db")
            try:
                from simulation_engine.models import Scenario

                s = Scenario(id="s1", name="Scenario One", description="desc",
                             conditions={"env": "prod"}, variables={"x": 1},
                             status=ScenarioStatus.DRAFT.value)
                storage.save_scenario(s)
                self.assertEqual(storage.count_scenarios(), 1)

                got = storage.get_scenario("s1")
                self.assertIsNotNone(got)
                self.assertEqual(got.name, "Scenario One")
                self.assertEqual(got.conditions, {"env": "prod"})

                all_scen = storage.list_scenarios()
                self.assertEqual(len(all_scen), 1)

                storage.save_scenario(Scenario(id="s1", name="Updated", status=ScenarioStatus.RUNNING.value))
                got = storage.get_scenario("s1")
                self.assertEqual(got.name, "Updated")
                self.assertEqual(got.status, ScenarioStatus.RUNNING.value)

                ok = storage.delete_scenario("s1")
                self.assertTrue(ok)
                self.assertIsNone(storage.get_scenario("s1"))
                self.assertEqual(storage.count_scenarios(), 0)
            finally:
                storage.close()

    def test_outcome_predicted_vs_measured_separation(self):
        with tempfile.TemporaryDirectory() as tmp:
            storage = SimulationStorage(Path(tmp) / "simulation_engine.db")
            try:
                from simulation_engine.models import Scenario, Outcome
                storage.save_scenario(Scenario(id="s1", name="S", status=ScenarioStatus.DRAFT.value))

                storage.save_outcome(Outcome(id="o1", scenario_id="s1", label="Win", probability=0.8,
                                             impact=0.6, risk=0.2, predicted=True, measured=False))
                storage.save_outcome(Outcome(id="o2", scenario_id="s1", label="Loss", probability=0.2,
                                             impact=0.9, risk=0.8, predicted=True, measured=False))

                predicted = storage.list_outcomes("s1", predicted=True, measured=False)
                self.assertEqual(len(predicted), 2)
                measured = storage.list_outcomes("s1", predicted=False, measured=True)
                self.assertEqual(len(measured), 0)

                o = storage.get_outcome("o1")
                o.measured = True
                o.measured_value = 0.9
                storage.save_outcome(o)

                predicted = storage.list_outcomes("s1", predicted=True, measured=False)
                self.assertEqual(len(predicted), 1)
                measured = storage.list_outcomes("s1", measured=True)
                self.assertEqual(len(measured), 1)
                self.assertEqual(measured[0].measured_value, 0.9)
            finally:
                storage.close()

    def test_run_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            storage = SimulationStorage(Path(tmp) / "simulation_engine.db")
            try:
                from simulation_engine.models import Scenario, SimulationRun
                storage.save_scenario(Scenario(id="s1", name="S", status=ScenarioStatus.DRAFT.value))

                run = SimulationRun(id="r1", scenario_id="s1", status=RunStatus.RUNNING.value)
                storage.save_run(run)

                got = storage.get_run("r1")
                self.assertEqual(got.status, RunStatus.RUNNING.value)

                runs = storage.list_runs(scenario_id="s1")
                self.assertEqual(len(runs), 1)

                run.status = RunStatus.PAUSED.value
                storage.save_run(run)
                self.assertEqual(storage.get_run("r1").status, RunStatus.PAUSED.value)

                ok = storage.delete_run("r1")
                self.assertTrue(ok)
                self.assertEqual(storage.count_runs(scenario_id="s1"), 0)
            finally:
                storage.close()

    def test_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            storage = SimulationStorage(Path(tmp) / "simulation_engine.db")
            try:
                from simulation_engine.models import Scenario, SimulationReport
                storage.save_scenario(Scenario(id="s1", name="S", status=ScenarioStatus.DRAFT.value))

                report = SimulationReport(id="rep1", scenario_id="s1", title="My Report",
                                          report_type="risk", content={"aggregate_risk": 0.4})
                storage.save_report(report)
                got = storage.get_report("rep1")
                self.assertEqual(got.title, "My Report")
                self.assertEqual(got.report_type, "risk")

                reports = storage.list_reports(scenario_id="s1")
                self.assertEqual(len(reports), 1)
                self.assertTrue(storage.delete_report("rep1"))
                self.assertEqual(len(storage.list_reports(scenario_id="s1")), 0)
            finally:
                storage.close()

    def test_stats(self):
        with tempfile.TemporaryDirectory() as tmp:
            storage = SimulationStorage(Path(tmp) / "simulation_engine.db")
            try:
                from simulation_engine.models import Scenario
                storage.save_scenario(Scenario(id="s1", name="S", status=ScenarioStatus.DRAFT.value))
                stats = storage.stats()
                self.assertEqual(stats["scenarios"], 1)
                self.assertIn("db_path", stats)
            finally:
                storage.close()


class TestSimulationService(unittest.TestCase):
    def test_create_and_list_scenarios(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc, storage = _tmp_service(tmp)
            try:
                res = svc.create_scenario("Market Launch", "Launch in Q1", {"region": "EU"}, {"budget": 100})
                self.assertTrue(res["ok"], res)
                sid = res["scenario"]["id"]
                self.assertEqual(res["scenario"]["status"], ScenarioStatus.DRAFT.value)

                got = svc.get_scenario(sid)
                self.assertIsNotNone(got)
                self.assertEqual(got["name"], "Market Launch")
                self.assertEqual(got["conditions"], {"region": "EU"})

                items = svc.list_scenarios()
                self.assertEqual(len(items), 1)
            finally:
                svc.close()

    def test_validation_rejects_bad_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc, storage = _tmp_service(tmp)
            try:
                with self.assertRaises(ValueError):
                    svc.create_scenario("")
                s = svc.create_scenario("S")
                sid = s["scenario"]["id"]
                with self.assertRaises(ValueError):
                    svc.add_outcome(sid, "Bad", 1.5, 0.5, 0.5)
                with self.assertRaises(ValueError):
                    svc.add_outcome(sid, "Bad", 0.5, -0.1, 0.5)
            finally:
                svc.close()

    def test_outcome_add_predicted_and_measurement(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc, storage = _tmp_service(tmp)
            try:
                s = svc.create_scenario("S")
                sid = s["scenario"]["id"]

                o1 = svc.add_outcome(sid, "Win", 0.8, 0.6, 0.2, predicted=True)
                self.assertTrue(o1["ok"])
                oid = o1["outcome"]["id"]

                m = svc.record_measurement(oid, 0.9)
                self.assertTrue(m["ok"])
                self.assertTrue(m["outcome"]["measured"])
                self.assertEqual(m["outcome"]["measured_value"], 0.9)

                predicted = svc.list_outcomes(sid, predicted=True, measured=False)
                self.assertEqual(len(predicted), 0)
                measured = svc.list_outcomes(sid, measured=True)
                self.assertEqual(len(measured), 1)
            finally:
                svc.close()

    def test_compare_outcomes(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc, storage = _tmp_service(tmp)
            try:
                s = svc.create_scenario("S")
                sid = s["scenario"]["id"]
                svc.add_outcome(sid, "A", 0.9, 0.5, 0.1)
                svc.add_outcome(sid, "B", 0.5, 0.9, 0.6)

                cmp = svc.compare_outcomes(sid)
                self.assertTrue(cmp["ok"])
                self.assertEqual(cmp["best"]["label"], "A")
                self.assertGreater(
                    cmp["ranked"][0]["probability"] * cmp["ranked"][0]["impact"] - cmp["ranked"][0]["risk"],
                    cmp["ranked"][1]["probability"] * cmp["ranked"][1]["impact"] - cmp["ranked"][1]["risk"],
                )
            finally:
                svc.close()

    def test_analyze_risk(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc, storage = _tmp_service(tmp)
            try:
                s = svc.create_scenario("S")
                sid = s["scenario"]["id"]
                svc.add_outcome(sid, "High", 0.9, 0.9, 0.9, predicted=True)
                svc.add_outcome(sid, "Low", 0.1, 0.1, 0.1, predicted=True)

                risk = svc.analyze_risk(sid)
                self.assertTrue(risk["ok"])
                self.assertGreater(risk["aggregate_predicted_risk"], 0)
                self.assertEqual(len(risk["high_risk_predicted"]), 1)
                self.assertEqual(risk["high_risk_predicted"][0]["label"], "High")
            finally:
                svc.close()

    def test_run_lifecycle_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc, storage = _tmp_service(tmp)
            try:
                s = svc.create_scenario("S")
                sid = s["scenario"]["id"]

                started = svc.start_run(sid)
                self.assertTrue(started["ok"])
                rid = started["run"]["id"]
                self.assertEqual(started["run"]["status"], RunStatus.RUNNING.value)
                self.assertFalse(started["run"]["results"]["measured"])

                dup = svc.start_run(sid)
                self.assertFalse(dup["ok"])

                paused = svc.pause_run(rid)
                self.assertTrue(paused["ok"])
                self.assertEqual(paused["run"]["status"], RunStatus.PAUSED.value)

                stopped = svc.stop_run(rid)
                self.assertTrue(stopped["ok"])
                self.assertEqual(stopped["run"]["status"], RunStatus.STOPPED.value)
            finally:
                svc.close()

    def test_report_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc, storage = _tmp_service(tmp)
            try:
                s = svc.create_scenario("S")
                sid = s["scenario"]["id"]

                rep = svc.generate_report(sid, "Quarterly Risk", "risk")
                self.assertTrue(rep["ok"])
                self.assertEqual(rep["report"]["report_type"], "risk")
                self.assertIn("aggregate_predicted_risk", rep["report"]["content"])

                rep2 = svc.generate_report(sid, "Outcome Comparison", "comparison")
                self.assertTrue(rep2["ok"])
                self.assertEqual(rep2["report"]["report_type"], "comparison")
                self.assertIn("ranked", rep2["report"]["content"])

                reports = svc.list_reports(scenario_id=sid)
                self.assertEqual(len(reports), 2)
            finally:
                svc.close()

    def test_oracle_consult(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc, storage = _tmp_service(tmp, oracle=_FakeOracle())
            try:
                s = svc.create_scenario("S")
                sid = s["scenario"]["id"]

                res = svc.oracle_consult(sid, "Should we proceed?")
                self.assertTrue(res["ok"])
                self.assertEqual(res["oracle"]["advice"], "proceed")
                self.assertIn("note", res)
            finally:
                svc.close()

    def test_oracle_not_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc, storage = _tmp_service(tmp, oracle=None)
            try:
                s = svc.create_scenario("S")
                sid = s["scenario"]["id"]
                res = svc.oracle_consult(sid, "question")
                self.assertFalse(res["ok"])
                self.assertEqual(res["error"], "Oracle Engine module is not available.")
            finally:
                svc.close()


class TestFlaskIntegration(unittest.TestCase):
    def _make_client(self, tmp):
        cfg = SimulationConfig(base_dir=tmp)
        db_path = Path(tmp) / "simulation_engine.db"
        storage = SimulationStorage(db_path)
        svc = SimulationEngineService(base_dir=tmp, config=cfg, storage=storage)
        svc._owns_storage = True
        engine = NeuralCoreEngine(config=CoreConfig(base_dir=tmp, disabled_modules=[]))
        engine.simulation_engine_module = type("M", (), {"service": svc})()
        app = create_app(engine=engine, auto_start=False)
        return app.test_client(), svc, engine

    def test_api_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            client, svc, engine = self._make_client(tmp)
            try:
                # Create scenario
                resp = client.post("/api/simulation/scenarios", json={
                    "name": "Test Scenario", "description": "d",
                    "conditions": {"env": "prod"}, "variables": {"x": 1},
                })
                self.assertEqual(resp.status_code, 201, resp.get_json())
                data = resp.get_json()
                self.assertTrue(data["ok"])
                sid = data["scenario"]["id"]

                # List scenarios
                resp = client.get("/api/simulation/scenarios")
                self.assertEqual(resp.status_code, 200)
                items = resp.get_json()["items"]
                self.assertGreaterEqual(len(items), 1)

                # Get scenario
                resp = client.get(f"/api/simulation/scenarios/{sid}")
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.get_json()["scenario"]["name"], "Test Scenario")

                # Add outcome
                resp = client.post(f"/api/simulation/scenarios/{sid}/outcomes", json={
                    "label": "Win", "probability": 0.8, "impact": 0.6, "risk": 0.2,
                })
                self.assertEqual(resp.status_code, 201, resp.get_json())
                oid = resp.get_json()["outcome"]["id"]

                # Compare outcomes
                resp = client.get(f"/api/simulation/scenarios/{sid}/compare")
                self.assertEqual(resp.status_code, 200)
                self.assertTrue(resp.get_json()["ok"])

                # Risk analysis
                resp = client.get(f"/api/simulation/scenarios/{sid}/risk")
                self.assertEqual(resp.status_code, 200)
                self.assertTrue(resp.get_json()["ok"])

                # Start run
                resp = client.post("/api/simulation/runs", json={"scenario_id": sid})
                self.assertEqual(resp.status_code, 201, resp.get_json())
                rid = resp.get_json()["run"]["id"]

                # Pause run
                resp = client.post(f"/api/simulation/runs/{rid}", json={"action": "pause"})
                self.assertEqual(resp.status_code, 200)

                # Stop run
                resp = client.post(f"/api/simulation/runs/{rid}", json={"action": "stop"})
                self.assertEqual(resp.status_code, 200)

                # Record measurement
                resp = client.post(f"/api/simulation/outcomes/{oid}/measure", json={"value": 0.9})
                self.assertEqual(resp.status_code, 200)

                # Generate report
                resp = client.post("/api/simulation/reports", json={
                    "scenario_id": sid, "title": "R", "report_type": "risk",
                })
                self.assertEqual(resp.status_code, 201, resp.get_json())

                # List reports
                resp = client.get("/api/simulation/reports")
                self.assertEqual(resp.status_code, 200)

                # Oracle consult (no oracle wired)
                resp = client.post(f"/api/simulation/scenarios/{sid}/oracle", json={"question": "go?"})
                self.assertIn(resp.status_code, (200, 400, 503))
                self.assertFalse(resp.get_json()["ok"])
                self.assertEqual(resp.get_json()["error"], "Oracle Engine module is not available.")

                # Status
                resp = client.get("/api/simulation/status")
                self.assertEqual(resp.status_code, 200)
                self.assertTrue(resp.get_json()["hypothetical_only"])
                self.assertTrue(resp.get_json()["no_external_operations"])
            finally:
                svc.close()
                try:
                    engine.logger.close()
                except Exception:
                    pass


if __name__ == "__main__":
    unittest.main(verbosity=2)
