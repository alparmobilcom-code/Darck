"""
DARCK NEURAL CORE — Dark Omniscience Unit Tests (Phase 03)
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import NeuralCoreEngine, CoreConfig
from dark_omniscience import (
    OmniscienceConfig,
    OmniscienceService,
    load_omniscience_config,
    save_omniscience_config,
)


class TestOmniscienceConfig(unittest.TestCase):
    def test_save_load_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "dark_omniscience.json"
            cfg = OmniscienceConfig(
                base_dir=tmp,
                max_sources=50,
                max_report_items=25,
                stale_threshold_seconds=3600,
            )
            save_omniscience_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())
            loaded = load_omniscience_config(config_path=cfg_path, base_dir=tmp)
            self.assertEqual(loaded.max_sources, 50)
            self.assertEqual(loaded.max_report_items, 25)
            self.assertEqual(loaded.stale_threshold_seconds, 3600)

    def test_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            OmniscienceConfig(max_sources=0).validate()
        with self.assertRaises(ValueError):
            OmniscienceConfig(max_report_items=0).validate()
        with self.assertRaises(ValueError):
            OmniscienceConfig(stale_threshold_seconds=30).validate()

    def test_public_dict(self):
        cfg = OmniscienceConfig()
        public = cfg.to_public_dict()
        self.assertIn("max_sources", public)
        self.assertIn("max_report_items", public)
        self.assertIn("stale_threshold_seconds", public)


class TestOmniscienceService(unittest.TestCase):
    def _make_service(self, tmp):
        cfg = OmniscienceConfig(base_dir=tmp)
        return OmniscienceService(base_dir=tmp, config=cfg)

    def test_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            st = svc.status()
            self.assertTrue(st["ok"])
            self.assertEqual(st["phase"], "03")
            self.assertEqual(st["display_name"], "Dark Omniscience")
            self.assertFalse(st["web_hunter_available"])
            self.assertFalse(st["deep_reader_available"])
            self.assertFalse(st["knowledge_vault_available"])
            svc.close()

    def test_verify_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.verify_source("web", "https://example.com/page1", content="page content")
            self.assertTrue(result["verified"])
            self.assertEqual(result["source_type"], "web")
            self.assertEqual(result["url"], "https://example.com/page1")
            self.assertIsNotNone(result["content_hash"])
            # Persisted
            src = svc.storage.get_source(result["source_id"])
            self.assertIsNotNone(src)
            self.assertEqual(src["source_type"], "web")
            svc.close()

    def test_detect_stale_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            # No sources initially
            result = svc.detect_stale_sources()
            self.assertEqual(result["total"], 0)
            self.assertEqual(result["stale_count"], 0)
            svc.close()

    def test_generate_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            svc.verify_source("web", "https://example.com/a", content="content a")
            svc.verify_source("reader", "https://example.com/b", content="content b")
            report = svc.generate_report(query="test query")
            self.assertIn("report_id", report)
            self.assertEqual(report["query"], "test query")
            self.assertEqual(report["sources_count"], 2)
            self.assertEqual(report["verified_count"], 2)
            self.assertIn("result", report)
            # Persisted
            fetched = svc.get_report(report["report_id"])
            self.assertIsNotNone(fetched)
            self.assertEqual(fetched["query"], "test query")
            svc.close()

    def test_list_sources_and_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            svc.verify_source("web", "https://example.com/x", content="x")
            sources = svc.list_sources()
            self.assertGreaterEqual(len(sources), 1)
            report = svc.generate_report("q")
            reports = svc.list_reports()
            self.assertGreaterEqual(len(reports), 1)
            svc.close()


class TestEngineIntegration(unittest.TestCase):
    def test_module_starts_via_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = NeuralCoreEngine(config=CoreConfig(base_dir=tmp, disabled_modules=[]))
            st = engine.start()
            try:
                states = {m["name"]: m["state"] for m in st["modules"]["items"]}
                self.assertEqual(states.get("dark_omniscience"), "operational")
                self.assertIsNotNone(engine.dark_omniscience)
                self.assertEqual(engine.dark_omniscience.status()["phase"], "03")
            finally:
                engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
