"""
DARCK NEURAL CORE — Continuous Evaluation Unit Tests (Phase 18)
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import NeuralCoreEngine, CoreConfig
from continuous_evaluation import (
    EvalConfig,
    ContinuousEvaluationService,
    load_eval_config,
    save_eval_config,
)


class TestEvalConfig(unittest.TestCase):
    def test_save_load_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "continuous_evaluation.json"
            cfg = EvalConfig(base_dir=tmp, max_latency_ms=3000, quality_threshold=0.9)
            save_eval_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())
            loaded = load_eval_config(config_path=cfg_path, base_dir=tmp)
            self.assertEqual(loaded.max_latency_ms, 3000)
            self.assertEqual(loaded.quality_threshold, 0.9)

    def test_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            EvalConfig(max_latency_ms=50).validate()
        with self.assertRaises(ValueError):
            EvalConfig(quality_threshold=1.5).validate()
        with self.assertRaises(ValueError):
            EvalConfig(quality_threshold=-0.1).validate()

    def test_public_dict(self):
        cfg = EvalConfig()
        public = cfg.to_public_dict()
        self.assertIn("max_latency_ms", public)
        self.assertIn("quality_threshold", public)


class TestContinuousEvaluationService(unittest.TestCase):
    def _make_service(self, tmp):
        cfg = EvalConfig(base_dir=tmp)
        return ContinuousEvaluationService(base_dir=tmp, config=cfg)

    def test_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            st = svc.status()
            self.assertTrue(st["ok"])
            self.assertEqual(st["phase"], "18")
            svc.close()

    def test_check_modules(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = NeuralCoreEngine(config=CoreConfig(base_dir=tmp, disabled_modules=[]))
            engine.start()
            try:
                svc = ContinuousEvaluationService(base_dir=tmp, config=EvalConfig(base_dir=tmp), engine=engine)
                result = svc.check_modules()
                self.assertTrue(result["ok"])
                self.assertGreater(result["total"], 0)
                self.assertEqual(result["passed"], result["total"])
                self.assertEqual(result["failed"], 0)
                svc.close()
            finally:
                engine.shutdown()

    def test_log_latency(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            r = svc.log_latency("test_op", 100.0)
            self.assertTrue(r["ok"])
            self.assertEqual(r["latency_ms"], 100.0)
            self.assertEqual(r["quality"], 1.0)
            # Over threshold
            r2 = svc.log_latency("slow_op", 10000.0)
            self.assertEqual(r2["quality"], 0.0)
            svc.close()

    def test_log_quality(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            r = svc.log_quality("test_mod", 0.9)
            self.assertTrue(r["ok"])
            self.assertEqual(r["status"], "pass")
            r2 = svc.log_quality("bad_mod", 0.5)
            self.assertEqual(r2["status"], "fail")
            svc.close()

    def test_get_and_list_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            svc.log_latency("op1", 50.0)
            runs = svc.list_runs()
            self.assertGreater(len(runs), 0)
            rid = runs[0]["id"]
            fetched = svc.get_run(rid)
            self.assertIsNotNone(fetched)
            self.assertEqual(fetched["id"], rid)
            svc.close()

    def test_list_runs_filtered(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            svc.log_latency("op1", 50.0)
            svc.log_quality("mod1", 0.9)
            lat_runs = svc.list_runs(run_type="latency")
            self.assertTrue(all(r["run_type"] == "latency" for r in lat_runs))
            svc.close()


class TestEngineIntegration(unittest.TestCase):
    def test_module_starts_via_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = NeuralCoreEngine(config=CoreConfig(base_dir=tmp, disabled_modules=[]))
            st = engine.start()
            try:
                states = {m["name"]: m["state"] for m in st["modules"]["items"]}
                self.assertEqual(states.get("continuous_evaluation"), "operational")
                self.assertIsNotNone(engine.continuous_evaluation)
            finally:
                engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
