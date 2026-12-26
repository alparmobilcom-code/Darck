"""
DARCK NEURAL CORE — Cognitive Architect Unit Tests (Phase 02)
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import NeuralCoreEngine, CoreConfig
from cognitive_architect import (
    CognitiveConfig,
    CognitiveArchitectService,
    load_cognitive_config,
    save_cognitive_config,
)


class TestCognitiveConfig(unittest.TestCase):
    def test_save_load_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "cognitive_architect.json"
            cfg = CognitiveConfig(base_dir=tmp, max_plan_steps=10, max_alternatives=3, uncertainty_threshold=0.5)
            save_cognitive_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())
            loaded = load_cognitive_config(config_path=cfg_path, base_dir=tmp)
            self.assertEqual(loaded.max_plan_steps, 10)
            self.assertEqual(loaded.max_alternatives, 3)
            self.assertEqual(loaded.uncertainty_threshold, 0.5)

    def test_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            CognitiveConfig(max_plan_steps=0).validate()
        with self.assertRaises(ValueError):
            CognitiveConfig(max_alternatives=0).validate()
        with self.assertRaises(ValueError):
            CognitiveConfig(uncertainty_threshold=1.5).validate()
        with self.assertRaises(ValueError):
            CognitiveConfig(uncertainty_threshold=-0.1).validate()

    def test_public_dict(self):
        cfg = CognitiveConfig()
        public = cfg.to_public_dict()
        self.assertIn("max_plan_steps", public)
        self.assertIn("max_alternatives", public)
        self.assertIn("uncertainty_threshold", public)


class TestCognitiveArchitectService(unittest.TestCase):
    def _make_service(self, tmp):
        cfg = CognitiveConfig(base_dir=tmp)
        return CognitiveArchitectService(base_dir=tmp, config=cfg)

    def test_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            st = svc.status()
            self.assertTrue(st["ok"])
            self.assertEqual(st["phase"], "02")
            svc.close()

    def test_decompose_task_simple(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.decompose_task("Analyze the report")
            self.assertEqual(len(result["subtasks"]), 1)
            self.assertEqual(result["subtasks"][0]["description"], "Analyze the report")
            svc.close()

    def test_decompose_task_compound(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.decompose_task("Fetch data and summarize it")
            self.assertGreaterEqual(len(result["subtasks"]), 1)
            svc.close()

    def test_compare_alternatives(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            alternatives = svc.compare_alternatives("Do something")
            self.assertEqual(len(alternatives), 2)
            scores = [a["score"] for a in alternatives]
            self.assertTrue(any(s >= 0.8 for s in scores))
            svc.close()

    def test_explain_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            steps = [{"step_id": "sub_1", "description": "step1", "order": 1}]
            alternatives = [{"id": "alt_2", "name": "Decomposed execution", "score": 0.8}]
            decision = svc.explain_decision("Do X", steps, alternatives, 0.25)
            self.assertEqual(decision["chosen_alternative"], "alt_2")
            self.assertFalse(decision["uncertainty_flag"])
            svc.close()

    def test_explain_decision_uncertain(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            steps = [{"step_id": "sub_1", "description": "step1", "order": 1}]
            alternatives = [{"id": "alt_1", "name": "Direct execution", "score": 0.7}]
            decision = svc.explain_decision("Do X", steps, alternatives, 0.5)
            self.assertTrue(decision["uncertainty_flag"])
            self.assertEqual(decision["uncertainty_value"], 0.5)
            svc.close()

    def test_route_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            routing = svc.route("mysterious task")
            self.assertEqual(routing["target_modules"], ["oracle_engine"])
            svc.close()

    def test_route_research(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            routing = svc.route("research public web sources")
            self.assertIn("web_hunter", routing["target_modules"])
            self.assertIn("knowledge_vault", routing["target_modules"])
            svc.close()

    def test_route_chat(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            routing = svc.route("chat with AI assistant")
            self.assertIn("ascension_chat", routing["target_modules"])
            svc.close()

    def test_create_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            plan = svc.create_plan("Research web sources and summarize findings")
            self.assertIn("plan_id", plan)
            self.assertEqual(plan["objective"], "Research web sources and summarize findings")
            self.assertGreaterEqual(len(plan["steps"]), 1)
            self.assertGreaterEqual(len(plan["alternatives"]), 2)
            self.assertIn("decision", plan)
            self.assertIn("uncertainty", plan)
            self.assertIn("routing", plan)
            self.assertEqual(plan["status"], "planned")
            # Verify persistence
            fetched = svc.get_plan(plan["plan_id"])
            self.assertIsNotNone(fetched)
            self.assertEqual(fetched["objective"], plan["objective"])
            svc.close()

    def test_list_plans(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            svc.create_plan("Task one")
            svc.create_plan("Task two")
            plans = svc.list_plans()
            self.assertGreaterEqual(len(plans), 2)
            svc.close()


class TestEngineIntegration(unittest.TestCase):
    def test_module_starts_via_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = NeuralCoreEngine(config=CoreConfig(base_dir=tmp, disabled_modules=[]))
            st = engine.start()
            try:
                states = {m["name"]: m["state"] for m in st["modules"]["items"]}
                self.assertEqual(states.get("cognitive_architect"), "operational")
                self.assertIsNotNone(engine.cognitive_architect)
                self.assertEqual(engine.cognitive_architect.status()["phase"], "02")
            finally:
                engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
