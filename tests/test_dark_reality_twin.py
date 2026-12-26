"""
DARCK NEURAL CORE — Dark Reality Engine & Dark Digital Twin Unit Tests (Phase 07-08)
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import NeuralCoreEngine, CoreConfig
from dark_reality_engine import (
    RealityConfig,
    RealityService,
    WhatIfScenario,
    load_reality_config,
    save_reality_config,
)
from dark_digital_twin import (
    DependencyEntry,
    TwinConfig,
    TwinService,
    TwinSnapshot,
    load_twin_config,
    save_twin_config,
)


class TestRealityConfig(unittest.TestCase):
    def test_save_load_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "dark_reality_engine.json"
            cfg = RealityConfig(
                base_dir=tmp,
                max_what_if_scenarios=100,
                max_comparisons_per_scenario=50,
                max_json_bytes=4096,
                expected_vs_actual_enabled=True,
                what_if_enabled=False,
                memory_limit_mb=2048,
            )
            save_reality_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())
            loaded = load_reality_config(config_path=cfg_path, base_dir=tmp)
            self.assertEqual(loaded.max_what_if_scenarios, 100)
            self.assertEqual(loaded.max_comparisons_per_scenario, 50)
            self.assertEqual(loaded.max_json_bytes, 4096)
            self.assertTrue(loaded.expected_vs_actual_enabled)
            self.assertFalse(loaded.what_if_enabled)
            self.assertEqual(loaded.memory_limit_mb, 2048)

    def test_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            RealityConfig(max_what_if_scenarios=0).validate()
        with self.assertRaises(ValueError):
            RealityConfig(max_json_bytes=100).validate()
        with self.assertRaises(ValueError):
            RealityConfig(memory_limit_mb=100).validate()

    def test_public_dict(self):
        cfg = RealityConfig()
        public = cfg.to_public_dict()
        self.assertIn("max_what_if_scenarios", public)
        self.assertIn("expected_vs_actual_enabled", public)
        self.assertIn("what_if_enabled", public)


class TestRealityService(unittest.TestCase):
    def _make_service(self, tmp, sim_engine=None):
        cfg = RealityConfig(base_dir=tmp)
        return RealityService(base_dir=tmp, config=cfg, simulation_engine=sim_engine)

    def test_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            st = svc.status()
            self.assertTrue(st["ok"])
            self.assertEqual(st["phase"], "07-08")
            self.assertEqual(st["display_name"], "Dark Reality Engine")
            self.assertTrue(st["expected_vs_actual_enabled"])
            self.assertTrue(st["what_if_enabled"])
            self.assertIn("stats", st)
            svc.close()

    def test_create_what_if_scenario(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.create_what_if_scenario(
                name="Test Scenario",
                description="A what-if test",
                conditions={"temp": 20},
                variables={"x": 1},
                hypothetical_changes={"temp": 25},
            )
            self.assertTrue(result["ok"])
            self.assertIsNotNone(result["scenario"]["scenario_id"])
            self.assertEqual(result["scenario"]["name"], "Test Scenario")
            self.assertEqual(result["scenario"]["status"], "draft")
            svc.close()

    def test_create_what_if_when_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = RealityConfig(base_dir=tmp, what_if_enabled=False)
            svc = RealityService(base_dir=tmp, config=cfg)
            result = svc.create_what_if_scenario(name="X")
            self.assertFalse(result["ok"])
            self.assertIn("disabled", result["error"])
            svc.close()

    def test_get_and_list_what_if_scenarios(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            r1 = svc.create_what_if_scenario(name="A")
            r2 = svc.create_what_if_scenario(name="B")
            got = svc.get_what_if_scenario(r1["scenario"]["scenario_id"])
            self.assertTrue(got["ok"])
            self.assertEqual(got["scenario"]["name"], "A")
            listed = svc.list_what_if_scenarios()
            self.assertTrue(listed["ok"])
            self.assertGreaterEqual(len(listed["scenarios"]), 2)
            svc.close()

    def test_create_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            sc = svc.create_what_if_scenario(name="Cmp Scenario")
            sid = sc["scenario"]["scenario_id"]
            comp = svc.create_comparison(sid, expected_value=0.8)
            self.assertTrue(comp["ok"])
            self.assertIsNotNone(comp["comparison"]["comparison_id"])
            self.assertEqual(comp["comparison"]["expected_value"], 0.8)
            svc.close()

    def test_create_comparison_invalid_expected(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            sc = svc.create_what_if_scenario(name="C")
            sid = sc["scenario"]["scenario_id"]
            result = svc.create_comparison(sid, expected_value=1.5)
            self.assertFalse(result["ok"])
            self.assertIn("between 0 and 1", result["error"])
            svc.close()

    def test_record_measurement(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            sc = svc.create_what_if_scenario(name="M")
            sid = sc["scenario"]["scenario_id"]
            comp = svc.create_comparison(sid, expected_value=0.5)
            cid = comp["comparison"]["comparison_id"]
            measured = svc.record_measurement(cid, measured_value=0.7, source="test")
            self.assertTrue(measured["ok"])
            self.assertEqual(measured["expected_value"], 0.5)
            self.assertEqual(measured["actual_value"], 0.7)
            self.assertAlmostEqual(measured["delta"], 0.2, places=4)
            svc.close()

    def test_record_measurement_nonexistent(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.record_measurement("cmp_nonexistent", measured_value=0.5)
            self.assertFalse(result["ok"])
            self.assertIn("not found", result["error"])
            svc.close()

    def test_compare_expected_vs_actual(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            sc = svc.create_what_if_scenario(name="Agg")
            sid = sc["scenario"]["scenario_id"]
            svc.create_comparison(sid, expected_value=0.4)
            svc.create_comparison(sid, expected_value=0.6)
            svc.record_measurement("cmp_placeholder", measured_value=0.5)  # wrong id, ignored
            agg = svc.compare_expected_vs_actual(sid)
            self.assertTrue(agg["ok"])
            self.assertEqual(agg["total_comparisons"], 2)
            self.assertEqual(agg["pending_count"], 2)
            svc.close()

    def test_get_comparison_nonexistent(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.get_comparison("cmp_nonexistent")
            self.assertFalse(result["ok"])
            self.assertIn("not found", result["error"])
            svc.close()


class TestTwinConfig(unittest.TestCase):
    def test_save_load_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "dark_digital_twin.json"
            cfg = TwinConfig(
                base_dir=tmp,
                max_snapshots=100,
                max_dependencies_per_snapshot=50,
                snapshot_ttl_seconds=3600,
                memory_limit_mb=2048,
            )
            save_twin_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())
            loaded = load_twin_config(config_path=cfg_path, base_dir=tmp)
            self.assertEqual(loaded.max_snapshots, 100)
            self.assertEqual(loaded.max_dependencies_per_snapshot, 50)
            self.assertEqual(loaded.snapshot_ttl_seconds, 3600)
            self.assertEqual(loaded.memory_limit_mb, 2048)
            self.assertTrue(loaded.read_only)

    def test_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            TwinConfig(max_snapshots=0).validate()
        with self.assertRaises(ValueError):
            TwinConfig(snapshot_ttl_seconds=30).validate()
        with self.assertRaises(ValueError):
            TwinConfig(memory_limit_mb=100).validate()

    def test_public_dict(self):
        cfg = TwinConfig()
        public = cfg.to_public_dict()
        self.assertIn("max_snapshots", public)
        self.assertIn("read_only", public)
        self.assertIn("snapshot_ttl_seconds", public)


class TestTwinService(unittest.TestCase):
    def _make_service(self, tmp, engine=None):
        cfg = TwinConfig(base_dir=tmp)
        return TwinService(base_dir=tmp, config=cfg, engine=engine)

    def test_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            st = svc.status()
            self.assertTrue(st["ok"])
            self.assertEqual(st["phase"], "07-08")
            self.assertEqual(st["display_name"], "Dark Digital Twin")
            self.assertTrue(st["read_only"])
            self.assertIn("stats", st)
            svc.close()

    def test_capture_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            snap = svc.capture_snapshot(target="test_module", target_type="module")
            self.assertTrue(snap["ok"])
            self.assertIsNotNone(snap["snapshot"]["snapshot_id"])
            self.assertEqual(snap["snapshot"]["target"], "test_module")
            self.assertEqual(snap["snapshot"]["target_type"], "module")
            self.assertEqual(snap["snapshot"]["status"], "captured")
            svc.close()

    def test_capture_snapshot_when_not_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = TwinConfig(base_dir=tmp, read_only=False)
            svc = TwinService(base_dir=tmp, config=cfg)
            result = svc.capture_snapshot(target="x")
            self.assertFalse(result["ok"])
            self.assertIn("read-only", result["error"].lower())
            svc.close()

    def test_get_and_list_snapshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            s1 = svc.capture_snapshot(target="mod_a")
            s2 = svc.capture_snapshot(target="mod_b")
            got = svc.get_snapshot(s1["snapshot"]["snapshot_id"])
            self.assertTrue(got["ok"])
            self.assertEqual(got["snapshot"]["target"], "mod_a")
            listed = svc.list_snapshots()
            self.assertTrue(listed["ok"])
            self.assertGreaterEqual(len(listed["snapshots"]), 2)
            svc.close()

    def test_add_dependency(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            snap = svc.capture_snapshot(target="mod_c")
            sid = snap["snapshot"]["snapshot_id"]
            dep = svc.add_dependency(
                sid,
                name="dep_a",
                dep_type="library",
                status="ok",
                version="1.0.0",
                details={"path": "/lib/a"},
            )
            self.assertTrue(dep["ok"])
            self.assertEqual(dep["entry"]["name"], "dep_a")
            self.assertEqual(dep["entry"]["type"], "library")
            deps = svc.list_dependencies(sid)
            self.assertTrue(deps["ok"])
            self.assertEqual(len(deps["dependencies"]), 1)
            svc.close()

    def test_add_dependency_nonexistent_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.add_dependency("snap_nonexistent", name="x", dep_type="y", status="z")
            self.assertFalse(result["ok"])
            self.assertIn("not found", result["error"])
            svc.close()

    def test_cleanup_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = TwinConfig(base_dir=tmp, snapshot_ttl_seconds=60)
            svc = TwinService(base_dir=tmp, config=cfg)
            svc.capture_snapshot(target="mod_d")
            removed = svc.cleanup_stale()
            self.assertTrue(removed["ok"])
            self.assertIn("removed", removed)
            svc.close()


class TestEngineIntegration(unittest.TestCase):
    def test_both_modules_start_via_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = NeuralCoreEngine(config=CoreConfig(base_dir=tmp, disabled_modules=[]))
            st = engine.start()
            try:
                states = {m["name"]: m["state"] for m in st["modules"]["items"]}
                self.assertEqual(states.get("dark_reality_engine"), "operational")
                self.assertEqual(states.get("dark_digital_twin"), "operational")
                self.assertIsNotNone(engine.dark_reality_engine)
                self.assertEqual(engine.dark_reality_engine.status()["phase"], "07-08")
                self.assertIsNotNone(engine.dark_digital_twin)
                self.assertEqual(engine.dark_digital_twin.status()["phase"], "07-08")
            finally:
                engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
