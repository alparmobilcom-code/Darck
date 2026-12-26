"""
DARCK NEURAL CORE — Dark Dev Studio Unit Tests (Phase 05)
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import NeuralCoreEngine, CoreConfig
from dark_dev_studio import (
    DevStudioConfig,
    DevStudioService,
    load_dev_studio_config,
    save_dev_studio_config,
)


class TestDevStudioConfig(unittest.TestCase):
    def test_save_load_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "dark_dev_studio.json"
            cfg = DevStudioConfig(
                base_dir=tmp,
                max_files_per_inspection=50,
                max_backups=30,
                rollback_enabled=False,
                test_command_timeout_s=30,
                diff_context_lines=5,
                require_backup_before_edit=False,
            )
            save_dev_studio_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())
            loaded = load_dev_studio_config(config_path=cfg_path, base_dir=tmp)
            self.assertEqual(loaded.max_files_per_inspection, 50)
            self.assertEqual(loaded.max_backups, 30)
            self.assertFalse(loaded.rollback_enabled)
            self.assertEqual(loaded.test_command_timeout_s, 30)
            self.assertEqual(loaded.diff_context_lines, 5)
            self.assertFalse(loaded.require_backup_before_edit)

    def test_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            DevStudioConfig(max_files_per_inspection=0).validate()
        with self.assertRaises(ValueError):
            DevStudioConfig(max_backups=0).validate()
        with self.assertRaises(ValueError):
            DevStudioConfig(test_command_timeout_s=0).validate()
        with self.assertRaises(ValueError):
            DevStudioConfig(diff_context_lines=-1).validate()

    def test_public_dict(self):
        cfg = DevStudioConfig()
        public = cfg.to_public_dict()
        self.assertIn("max_files_per_inspection", public)
        self.assertIn("max_backups", public)
        self.assertIn("rollback_enabled", public)
        self.assertIn("test_runner", public)


class TestDevStudioService(unittest.TestCase):
    def _make_service(self, tmp):
        cfg = DevStudioConfig(base_dir=tmp)
        return DevStudioService(base_dir=tmp, config=cfg)

    def test_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            st = svc.status()
            self.assertTrue(st["ok"])
            self.assertEqual(st["phase"], "05")
            self.assertEqual(st["display_name"], "Dark Dev Studio")
            self.assertTrue(st["rollback_enabled"])
            svc.close()

    def test_inspect_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            # Create a dummy file to inspect
            (Path(tmp) / "sample.txt").write_text("hello")
            result = svc.inspect_directory(".", limit=100)
            self.assertTrue(result["ok"])
            self.assertGreaterEqual(result["result"]["file_count"], 1)
            self.assertIsNotNone(result["inspection_id"])
            svc.close()

    def test_inspect_directory_escapes_root_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.inspect_directory("../..")
            self.assertFalse(result["ok"])
            self.assertIn("escapes", result["error"])
            svc.close()

    def test_backup_and_compute_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            target = Path(tmp) / "edit_me.txt"
            target.write_text("original line\nsecond line\n")
            bkp = svc.backup_file("edit_me.txt")
            self.assertTrue(bkp["ok"])
            self.assertIsNotNone(bkp["backup_id"])
            self.assertIsNotNone(bkp["sha256"])
            diff = svc.compute_diff("edit_me.txt", "original line\nmodified second line\n")
            self.assertTrue(diff["ok"])
            self.assertTrue(diff["changed"])
            self.assertGreater(diff["lines_added"], 0)
            self.assertGreater(diff["lines_removed"], 0)
            svc.close()

    def test_propose_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            target = Path(tmp) / "propose_me.txt"
            target.write_text("original content\n")
            prop = svc.propose_edit("propose_me.txt", "new content\n", rationale="test rationale")
            self.assertTrue(prop["ok"])
            self.assertTrue(prop["changed"])
            self.assertIsNotNone(prop["edit_id"])
            self.assertIsNotNone(prop["backup_id"])
            self.assertIn("diff", prop)
            self.assertGreater(prop["lines_added"], 0)
            svc.close()

    def test_apply_and_rollback_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            target = Path(tmp) / "apply_me.txt"
            target.write_text("before\n")
            prop = svc.propose_edit("apply_me.txt", "after\n", rationale="apply test")
            edit_id = prop["edit_id"]
            applied = svc.apply_edit_with_content(edit_id, "after\n", actor="tester")
            self.assertTrue(applied["ok"])
            self.assertEqual(applied["status"], "applied")
            self.assertEqual(target.read_text(encoding="utf-8"), "after\n")
            # Rollback
            rolled = svc.rollback_edit(edit_id, actor="tester")
            self.assertTrue(rolled["ok"])
            self.assertEqual(rolled["status"], "rolled_back")
            self.assertEqual(target.read_text(encoding="utf-8"), "before\n")
            svc.close()

    def test_apply_edit_nonexistent_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.apply_edit_with_content("edit_nonexistent", "content", actor="tester")
            self.assertFalse(result["ok"])
            self.assertIn("not found", result["error"])
            svc.close()

    def test_run_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.run_tests(command=["python", "-m", "py_compile", __file__], approved_by="tester", timeout_s=30)
            self.assertTrue(result["ok"])
            self.assertIn("run_id", result)
            self.assertIsNotNone(result["exit_code"])
            svc.close()

    def test_list_inspections_and_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            svc.inspect_directory(".", limit=50)
            inspections = svc.list_inspections()
            self.assertGreaterEqual(len(inspections), 1)
            edits = svc.list_edits()
            self.assertEqual(len(edits), 0)
            svc.close()


class TestEngineIntegration(unittest.TestCase):
    def test_module_starts_via_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = NeuralCoreEngine(config=CoreConfig(base_dir=tmp, disabled_modules=[]))
            st = engine.start()
            try:
                states = {m["name"]: m["state"] for m in st["modules"]["items"]}
                self.assertEqual(states.get("dark_dev_studio"), "operational")
                self.assertIsNotNone(engine.dark_dev_studio)
                self.assertEqual(engine.dark_dev_studio.status()["phase"], "05")
            finally:
                engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
