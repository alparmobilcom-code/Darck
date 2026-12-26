"""
DARCK NEURAL CORE — Dark Autonomy Unit Tests (Phase 04)
"""

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path

from core import NeuralCoreEngine, CoreConfig
from dark_autonomy import (
    AutonomyConfig,
    AutonomyService,
    load_autonomy_config,
    save_autonomy_config,
)


class TestAutonomyConfig(unittest.TestCase):
    def test_save_load_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "dark_autonomy.json"
            cfg = AutonomyConfig(
                base_dir=tmp,
                max_steps_per_workflow=10,
                max_step_retries=2,
                max_background_tasks=20,
                approval_required_for_destructive=False,
                command_timeout_s=15,
            )
            save_autonomy_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())
            loaded = load_autonomy_config(config_path=cfg_path, base_dir=tmp)
            self.assertEqual(loaded.max_steps_per_workflow, 10)
            self.assertEqual(loaded.max_step_retries, 2)
            self.assertEqual(loaded.max_background_tasks, 20)
            self.assertFalse(loaded.approval_required_for_destructive)
            self.assertEqual(loaded.command_timeout_s, 15)

    def test_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            AutonomyConfig(max_steps_per_workflow=0).validate()
        with self.assertRaises(ValueError):
            AutonomyConfig(max_step_retries=-1).validate()
        with self.assertRaises(ValueError):
            AutonomyConfig(max_background_tasks=0).validate()
        with self.assertRaises(ValueError):
            AutonomyConfig(command_timeout_s=0).validate()

    def test_public_dict(self):
        cfg = AutonomyConfig()
        public = cfg.to_public_dict()
        self.assertIn("max_steps_per_workflow", public)
        self.assertIn("max_step_retries", public)
        self.assertIn("approval_required_for_destructive", public)
        self.assertIn("approval_required_for_external", public)


class TestAutonomyService(unittest.TestCase):
    def _make_service(self, tmp):
        cfg = AutonomyConfig(base_dir=tmp)
        return AutonomyService(base_dir=tmp, config=cfg)

    def test_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            st = svc.status()
            self.assertTrue(st["ok"])
            self.assertEqual(st["phase"], "04")
            self.assertEqual(st["display_name"], "Dark Autonomy")
            svc.close()

    def test_create_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            wf = svc.create_workflow("Deploy config update", actor="user")
            self.assertIn("workflow_id", wf)
            self.assertEqual(wf["request"], "Deploy config update")
            self.assertEqual(wf["status"], "planned")
            fetched = svc.get_workflow(wf["workflow_id"])
            self.assertIsNotNone(fetched)
            svc.close()

    def test_add_step_destructive_requires_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            wf = svc.create_workflow("Delete file", actor="user")
            step = svc.add_step(
                wf["workflow_id"],
                "del_file",
                "delete_file",
                destructive=True,
                external=False,
            )
            self.assertEqual(step["action"], "delete_file")
            self.assertTrue(step["requires_approval"])
            self.assertTrue(step["destructive"])
            self.assertFalse(step["external"])
            svc.close()

    def test_add_step_external_requires_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            wf = svc.create_workflow("Call external API", actor="user")
            step = svc.add_step(
                wf["workflow_id"],
                "ext_call",
                "http_request",
                destructive=False,
                external=True,
            )
            self.assertTrue(step["requires_approval"])
            self.assertTrue(step["external"])
            svc.close()

    def test_add_step_read_only_no_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            wf = svc.create_workflow("Read file", actor="user")
            step = svc.add_step(
                wf["workflow_id"],
                "read_file",
                "read",
                destructive=False,
                external=False,
            )
            self.assertFalse(step["requires_approval"])
            svc.close()

    def test_approval_request_and_grant(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            wf = svc.create_workflow("Destructive task", actor="user")
            step = svc.add_step(
                wf["workflow_id"],
                "del",
                "delete",
                destructive=True,
                external=False,
            )
            req = svc.request_approval(wf["workflow_id"], step["step_id"], "delete", actor="user")
            self.assertTrue(req["requires_approval"])
            granted = svc.grant_approval(req["approval_id"], actor="user")
            self.assertEqual(granted["status"], "approved")
            fetched = svc.get_step(step["step_id"])
            self.assertEqual(fetched["approval_status"], "approved")
            svc.close()

    def test_approval_request_and_reject(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            wf = svc.create_workflow("Destructive task", actor="user")
            step = svc.add_step(
                wf["workflow_id"],
                "del",
                "delete",
                destructive=True,
                external=False,
            )
            req = svc.request_approval(wf["workflow_id"], step["step_id"], "delete", actor="user")
            rejected = svc.reject_approval(req["approval_id"], actor="user", reason="Too risky")
            self.assertEqual(rejected["status"], "rejected")
            self.assertEqual(rejected["reason"], "Too risky")
            svc.close()

    def test_retry_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            wf = svc.create_workflow("Flaky task", actor="user")
            svc.add_step(wf["workflow_id"], "flaky", "do_thing", max_retries=3)
            svc.fail_step(wf["workflow_id"], "flaky", "transient error")
            step = svc.get_step("flaky")
            self.assertEqual(step["status"], "failed")
            retried = svc.retry_step(wf["workflow_id"], "flaky")
            self.assertEqual(retried["status"], "retrying")
            svc.close()

    def test_retry_step_exceeds_max(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            wf = svc.create_workflow("Failing task", actor="user")
            svc.add_step(wf["workflow_id"], "bad", "do_thing", max_retries=0)
            svc.fail_step(wf["workflow_id"], "bad", "error")
            result = svc.retry_step(wf["workflow_id"], "bad")
            self.assertFalse(result["ok"])
            self.assertIn("exceeded max retries", result["error"])
            svc.close()

    def test_complete_and_fail_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            wf = svc.create_workflow("Mixed task", actor="user")
            svc.add_step(wf["workflow_id"], "ok", "do_thing")
            svc.add_step(wf["workflow_id"], "no", "do_other")
            svc.complete_step(wf["workflow_id"], "ok", result={"output": "done"})
            svc.fail_step(wf["workflow_id"], "no", "boom")
            steps = svc.list_steps(wf["workflow_id"])
            statuses = {s["step_id"]: s["status"] for s in steps}
            self.assertEqual(statuses["ok"], "completed")
            self.assertEqual(statuses["no"], "failed")
            svc.close()

    def test_list_workflows_filtered(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            svc.create_workflow("Task A", actor="user")
            svc.create_workflow("Task B", actor="user")
            plans = svc.list_workflows(status="planned")
            self.assertGreaterEqual(len(plans), 2)
            svc.close()

    def test_background_task_without_scheduler(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)

            def work():
                return "done"

            result = svc.submit_background_task("test_job", work)
            self.assertFalse(result["ok"])
            self.assertIn("not available", result["error"])
            svc.close()


class TestEngineIntegration(unittest.TestCase):
    def test_module_starts_via_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = NeuralCoreEngine(config=CoreConfig(base_dir=tmp, disabled_modules=[]))
            st = engine.start()
            try:
                states = {m["name"]: m["state"] for m in st["modules"]["items"]}
                self.assertEqual(states.get("dark_autonomy"), "operational")
                self.assertIsNotNone(engine.dark_autonomy)
                self.assertEqual(engine.dark_autonomy.status()["phase"], "04")
            finally:
                engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
