"""
DARCK NEURAL CORE — Vision Intelligence Unit Tests (Phase 16)

Covers config validation, image upload, OCR hook, guarded analysis, image comparison,
result persistence, and engine integration.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import NeuralCoreEngine, CoreConfig
from vision_intelligence import (
    VisionConfig,
    VisionService,
    load_vision_config,
    save_vision_config,
    _ocr_available,
    run_ocr,
)


class TestVisionConfig(unittest.TestCase):
    def test_save_load_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "vision_intelligence.json"
            cfg = VisionConfig(base_dir=tmp, max_image_bytes=5 * 1024 * 1024)
            save_vision_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())
            loaded = load_vision_config(config_path=cfg_path, base_dir=tmp)
            self.assertEqual(loaded.max_image_bytes, 5 * 1024 * 1024)

    def test_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            VisionConfig(max_image_bytes=100).validate()
        with self.assertRaises(ValueError):
            VisionConfig(allowed_extensions=()).validate()

    def test_public_dict_includes_ocr_status(self):
        cfg = VisionConfig()
        public = cfg.to_public_dict()
        self.assertIn("ocr_available", public)


class TestVisionService(unittest.TestCase):
    def _make_service(self, tmp):
        cfg = VisionConfig(base_dir=tmp)
        return VisionService(base_dir=tmp, config=cfg)

    def _make_image(self, tmp, name="test.png", size=100):
        p = Path(tmp) / name
        p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * size)
        return p

    def test_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            st = svc.status()
            self.assertTrue(st["ok"])
            self.assertEqual(st["phase"], "16")
            self.assertFalse(st["vision_adapter_active"])
            svc.close()

    def test_upload_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            img = self._make_image(tmp)
            result = svc.upload_image(str(img))
            self.assertTrue(result["ok"], result)
            self.assertTrue(Path(result["stored_path"]).exists())
            self.assertEqual(len(result["image_hash"]), 64)
            svc.close()

    def test_upload_nonexistent_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.upload_image("/nonexistent/image.png")
            self.assertFalse(result["ok"])
            svc.close()

    def test_upload_unsupported_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            p = Path(tmp) / "test.txt"
            p.write_text("hello")
            result = svc.upload_image(str(p))
            self.assertFalse(result["ok"])
            svc.close()

    def test_analyze_guarded_without_adapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            img = self._make_image(tmp)
            result = svc.analyze_image(str(img))
            self.assertFalse(result["ok"])
            self.assertTrue(result.get("guarded"))
            svc.close()

    def test_compare_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            img_a = self._make_image(tmp, "a.png")
            img_b = self._make_image(tmp, "b.png")
            result = svc.compare_images(str(img_a), str(img_b))
            self.assertTrue(result["ok"], result)
            self.assertIn("identical", result["comparison"])
            svc.close()

    def test_compare_missing_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            img = self._make_image(tmp)
            result = svc.compare_images(str(img), "/nonexistent.png")
            self.assertFalse(result["ok"])
            svc.close()

    def test_ocr_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            img = self._make_image(tmp)
            result = svc.ocr_image(str(img))
            # OCR lib not available in test env
            self.assertFalse(result["ok"])
            svc.close()

    def test_list_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            img = self._make_image(tmp)
            svc.compare_images(str(img), str(img))
            results = svc.list_results()
            self.assertIsInstance(results, list)
            self.assertGreater(len(results), 0)
            svc.close()

    def test_get_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            img = self._make_image(tmp)
            cmp_result = svc.compare_images(str(img), str(img))
            rid = cmp_result["result_id"]
            fetched = svc.get_result(rid)
            self.assertIsNotNone(fetched)
            self.assertEqual(fetched["id"], rid)
            svc.close()


class TestEngineIntegration(unittest.TestCase):
    def test_module_starts_via_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = NeuralCoreEngine(config=CoreConfig(base_dir=tmp, disabled_modules=[]))
            st = engine.start()
            try:
                states = {m["name"]: m["state"] for m in st["modules"]["items"]}
                self.assertEqual(states.get("vision_intelligence"), "operational")
                self.assertIsNotNone(engine.vision_intelligence)
            finally:
                engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
