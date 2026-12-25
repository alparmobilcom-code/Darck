"""
DARCK NEURAL CORE — Phase 13 Ghost Agent Test Suite
Tests Ghost config, classification, planning, safety guards, service lifecycle,
storage, and Flask API endpoints.
"""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path

from app import create_app
from core import CoreConfig, NeuralCoreEngine
from ghost_agent.models import (
    Approval,
    GhostConfig,
    PlanStep,
    TaskClassification,
    Workflow,
    utc_now_iso,
)
from ghost_agent.planner import GhostPlanner
from ghost_agent.safety import GhostSafety, SafetyError
from ghost_agent.service import GhostAgentService
from ghost_agent.storage import GhostStorage


class _SlowHunter:
    """Stand-in web hunter that returns after a short delay."""

    def run_search(self, query_text, max_results=None, verify=None):
        time.sleep(0.25)
        return {
            "history": {"status": "completed"},
            "sources": [
                {
                    "url": "https://example.com",
                    "title": "Example",
                    "domain": "example.com",
                    "snippet": "result snippet",
                    "verification_status": "verified",
                    "http_status": 200,
                    "source_id": 1,
                }
            ],
            "stats": {},
        }


def _make_service(tmp: str):
    base = Path(tmp) / "proj"
    (base / "tests").mkdir(parents=True)
    (base / "demo.txt").write_text("original\n", encoding="utf-8")
    (base / "tests" / "test_ok.py").write_text(
        "import unittest\n\nclass DemoTest(unittest.TestCase):\n    def test_ok(self):\n        self.assertEqual(2 + 2, 4)\n\n",
        encoding="utf-8",
    )
    gc = GhostConfig(
        base_dir=str(base),
        db_path=str(Path(tmp) / "g" / "ghost.db"),
        backup_dir=str(Path(tmp) / "g" / "backups"),
        trash_dir=str(Path(tmp) / "g" / "trash"),
        inbox_dir=str(Path(tmp) / "g" / "inbox"),
    )
    svc = GhostAgentService(config=gc, code_intelligence=None, web_hunter=_SlowHunter())
    return svc, base


def _wait(svc, wid, timeout=10.0):
    deadline = time.time() + timeout
    wf = None
    while time.time() < deadline:
        wf = svc.get_workflow(wid)
        if wf is not None and wf["status"] in (
            "completed", "failed", "stopped", "blocked", "revoked",
        ):
            return wf
        time.sleep(0.05)
    return wf


class TestGhostConfig(unittest.TestCase):
    def test_load_and_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "proj"
            base.mkdir()
            cfg = GhostConfig(
                base_dir=str(base),
                db_path=str(Path(tmp) / "g" / "ghost.db"),
                backup_dir=str(Path(tmp) / "g" / "backups"),
                trash_dir=str(Path(tmp) / "g" / "trash"),
                inbox_dir=str(Path(tmp) / "g" / "inbox"),
            )
            self.assertEqual(cfg.base_dir, str(base))
            self.assertTrue(cfg.approval_required_for_write)
            self.assertTrue(cfg.require_approval_for_command)
            self.assertIn("unittest", cfg.allowed_commands)
            self.assertIn("py_compile", cfg.allowed_commands)
            self.assertNotIn("rm", cfg.allowed_commands)
            self.assertTrue(any(str(p).endswith(".env") for p in cfg.blocked_file_patterns))


class TestPlanner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        base = Path(self.tmp) / "proj"
        base.mkdir()
        gc = GhostConfig(
            base_dir=str(base),
            db_path=str(Path(self.tmp) / "g" / "ghost.db"),
            backup_dir=str(Path(self.tmp) / "g" / "backups"),
            trash_dir=str(Path(self.tmp) / "g" / "trash"),
            inbox_dir=str(Path(self.tmp) / "g" / "inbox"),
        )
        self.planner = GhostPlanner(gc)

    def test_classify_modify(self):
        c = self.planner.classify(
            "modify the config file.",
            files=["demo.txt"],
            edits=[{"path": "demo.txt", "operation": "modify", "content": "x"}],
        )
        self.assertIn(c.intent, ("file_change", "code_change"))
        self.assertTrue(c.requires_changes)
        self.assertGreaterEqual(c.confidence, 0.0)

    def test_classify_web(self):
        c = self.planner.classify("Search the web for recent news about Python.", query="Python news")
        self.assertEqual(c.intent, "research")
        self.assertIn("web_research", c.capabilities)

    def test_classify_document(self):
        c = self.planner.classify("Summarize the attached document.", document_path="docs/report.pdf")
        self.assertEqual(c.intent, "document_analysis")
        self.assertTrue(c.requires_documents)

    def test_build_workflow_steps_and_approvals(self):
        c = self.planner.classify("Modify demo.txt then run tests.", files=["demo.txt"], run_tests=True)
        wf = self.planner.build_workflow(
            "wf-1", "Modify demo.txt then run tests.", c, files=["demo.txt"],
            edits=[{"path": "demo.txt", "operation": "modify", "content": "x"}],
            run_tests=True, actor="tester",
        )
        self.assertEqual(wf.status, "ready")
        step_ids = [s.step_id for s in wf.steps]
        self.assertIn("understand", step_ids)
        self.assertIn("apply_changes", step_ids)
        self.assertIn("run_command", step_ids)
        apply_step = next(s for s in wf.steps if s.step_id == "apply_changes")
        self.assertTrue(apply_step.requires_approval)
        cmd_step = next(s for s in wf.steps if s.step_id == "run_command")
        self.assertTrue(cmd_step.requires_approval)


class TestSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.base = Path(self.tmp) / "proj"
        self.base.mkdir()
        (self.base / "tests").mkdir(parents=True)
        (self.base / "demo.txt").write_text("hello\n", encoding="utf-8")
        (self.base / "tests" / "test_ok.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    def t(self):\n        self.assertTrue(True)\n",
            encoding="utf-8",
        )
        gc = GhostConfig(
            base_dir=str(self.base),
            db_path=str(Path(self.tmp) / "g" / "ghost.db"),
            backup_dir=str(Path(self.tmp) / "g" / "backups"),
            trash_dir=str(Path(self.tmp) / "g" / "trash"),
            inbox_dir=str(Path(self.tmp) / "g" / "inbox"),
        )
        self.safety = GhostSafety(gc)

    def test_confine_path_blocks_traversal(self):
        with self.assertRaises(SafetyError):
            self.safety.resolve_project_path("../evil.txt", must_exist=False)

    def test_confine_path_blocks_sensitive_file(self):
        with self.assertRaises(SafetyError):
            self.safety.resolve_project_path(".env", must_exist=False)

    def test_confine_path_allows_relative(self):
        p = self.safety.resolve_project_path("demo.txt", must_exist=False)
        self.assertEqual(p, self.base.resolve() / "demo.txt")

    def test_backup_file(self):
        target = (self.base / "demo.txt").resolve()
        bp = self.safety.backup_file(target, reason="safety test")
        self.assertTrue(Path(bp).exists())

    def test_trash_and_restore(self):
        target = (self.base / "demo.txt").resolve()
        trash_path, manifest = self.safety.trash_file(
            target, change_id="ch-1", workflow_id="wf-1", step_id="step-1",
            operation="modify", actor="tester",
        )
        self.assertFalse(target.exists())
        self.assertTrue(trash_path.exists())
        self.assertTrue(self.safety.restore_from_manifest(manifest))
        self.assertTrue(target.exists())

    def test_command_allowlist_blocks_rm(self):
        with self.assertRaises(SafetyError):
            self.safety.run_restricted_command(["rm", "-rf", "."], actor="tester")

    def test_command_allowlist_allows_py_compile(self):
        result = self.safety.run_restricted_command(
            ["python", "-m", "py_compile", str((self.base / "tests" / "test_ok.py").resolve())],
            actor="tester",
            timeout_s=15,
        )
        self.assertTrue(result.get("ok"), result.get("output_excerpt"))

    def test_system_change_guard_denied(self):
        with self.assertRaises(SafetyError):
            self.safety.assert_system_change_allowed()


class TestStorage(unittest.TestCase):
    def test_crud_workflow_and_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = GhostStorage(db_path=str(Path(tmp) / "store.db"))
            try:
                classification = TaskClassification(
                    intent="file_change", complexity="moderate", language="en", confidence=0.8,
                    summary="file change", capabilities=["file_read"], risk_level="low",
                    requires_changes=True, requires_web=False, requires_documents=False,
                    requires_tests=False, sources=[],
                )
                step = PlanStep(
                    step_id="step-1", action="apply_changes", title="Apply",
                    description="Apply prepared file changes", dependencies=[],
                    params={}, requires_approval=True, risk_level="medium",
                )
                wf = Workflow(
                    workflow_id="wf-1", request="test", classification=classification,
                    status="draft", actor="user", steps=[step],
                )
                created = store.create_workflow(wf)
                self.assertEqual(created["workflow_id"], "wf-1")
                fetched = store.get_workflow("wf-1")
                self.assertIsNotNone(fetched)
                self.assertEqual(fetched["status"], "draft")

                store.update_workflow("wf-1", status="running")
                self.assertEqual(store.get_workflow("wf-1")["status"], "running")

                fetched_step = store.get_step("wf-1", "step-1")
                self.assertIsNotNone(fetched_step)
                self.assertEqual(fetched_step["status"], "pending")

                appr = Approval(
                    approval_id="appr-1", workflow_id="wf-1", step_id="step-1",
                    action="apply_changes", target="file changes", rationale="needs approval",
                    risk_level="medium", payload={}, requested_at=utc_now_iso(),
                )
                store.add_approval(appr)
                fetched_appr = store.get_approval("appr-1")
                self.assertIsNotNone(fetched_appr)
                self.assertEqual(fetched_appr["status"], "pending")

                store.update_approval("appr-1", status="approved")
                self.assertEqual(store.get_approval("appr-1")["status"], "approved")

                all_appr = store.list_approvals(workflow_id="wf-1")
                self.assertEqual(len(all_appr), 1)
            finally:
                store.close()


class TestServiceLifecycle(unittest.TestCase):
    def test_create_start_approve_apply_complete(self):
        tmp = tempfile.mkdtemp()
        svc, base = _make_service(tmp)
        try:
            wf = svc.create_task(
                "Modify demo.txt then run tests.",
                files=["demo.txt"],
                edits=[{"path": "demo.txt", "operation": "modify", "content": "original\nverified\n"}],
                run_tests=True,
                actor="tester",
            )
            wid = wf["workflow_id"]
            svc.start_execution(wid, actor="tester")
            wf = _wait(svc, wid)
            self.assertEqual(wf["status"], "waiting_approval")
            file_appr = [a for a in wf["approvals"] if a["action"] == "apply_file_changes"][0]
            svc.approve_approval(file_appr["approval_id"], actor="tester")
            wf = _wait(svc, wid)
            self.assertEqual(wf["status"], "waiting_approval")
            cmd_appr = [a for a in wf["approvals"] if a["action"] == "run_command"][0]
            svc.approve_approval(cmd_appr["approval_id"], actor="tester")
            wf = _wait(svc, wid)
            self.assertEqual(wf["status"], "completed")
            self.assertEqual((base / "demo.txt").read_text(encoding="utf-8"), "original\nverified\n")
            executions = wf.get("executions") or []
            self.assertTrue(any(e["action"] == "run_command" and e["ok"] for e in executions))
        finally:
            svc.close()

    def test_reject_blocks_workflow_and_file_unchanged(self):
        tmp = tempfile.mkdtemp()
        svc, base = _make_service(tmp)
        try:
            original = (base / "demo.txt").read_text(encoding="utf-8")
            wf = svc.create_task(
                "Modify demo.txt.",
                files=["demo.txt"],
                edits=[{"path": "demo.txt", "operation": "modify", "content": "tampered\n"}],
                actor="tester",
            )
            wid = wf["workflow_id"]
            svc.start_execution(wid, actor="tester")
            wf = _wait(svc, wid)
            self.assertEqual(wf["status"], "waiting_approval")
            file_appr = [a for a in wf["approvals"] if a["action"] == "apply_file_changes"][0]
            svc.reject_approval(file_appr["approval_id"], actor="tester", reason="nope")
            wf = _wait(svc, wid)
            self.assertEqual(wf["status"], "blocked")
            self.assertEqual((base / "demo.txt").read_text(encoding="utf-8"), original)
        finally:
            svc.close()

    def test_stop_deterministic(self):
        tmp = tempfile.mkdtemp()
        svc, base = _make_service(tmp)
        try:
            wf = svc.create_task(
                "Modify demo.txt.",
                files=["demo.txt"],
                edits=[{"path": "demo.txt", "operation": "modify", "content": "stopped\n"}],
                actor="tester",
            )
            wid = wf["workflow_id"]
            svc.start_execution(wid, actor="tester")
            wf = _wait(svc, wid)
            self.assertEqual(wf["status"], "waiting_approval")
            res = svc.stop_workflow(wid, actor="tester")
            self.assertTrue(res["ok"])
            wf = _wait(svc, wid)
            self.assertEqual(wf["status"], "stopped")
        finally:
            svc.close()

    def test_revoke_deterministic(self):
        tmp = tempfile.mkdtemp()
        svc, base = _make_service(tmp)
        try:
            wf = svc.create_task(
                "Modify demo.txt.",
                files=["demo.txt"],
                edits=[{"path": "demo.txt", "operation": "modify", "content": "revoked\n"}],
                actor="tester",
            )
            wid = wf["workflow_id"]
            svc.start_execution(wid, actor="tester")
            wf = _wait(svc, wid)
            self.assertEqual(wf["status"], "waiting_approval")
            res = svc.revoke_workflow(wid, actor="tester", reason="test revoke")
            self.assertTrue(res["ok"])
            wf = _wait(svc, wid)
            self.assertEqual(wf["status"], "revoked")
        finally:
            svc.close()

    def test_path_traversal_and_blocked_file_rejected(self):
        tmp = tempfile.mkdtemp()
        svc, base = _make_service(tmp)
        try:
            wf = svc.create_task("Escape.", edits=[{"path": "../evil.txt", "operation": "create", "content": "x"}])
            wid = wf["workflow_id"]
            svc.start_execution(wid, actor="tester")
            wf = _wait(svc, wid)
            self.assertEqual(wf["status"], "failed")
            self.assertFalse((Path(tmp) / "evil.txt").exists())

            wf2 = svc.create_task("Touch env.", edits=[{"path": ".env", "operation": "create", "content": "S=1"}])
            wid2 = wf2["workflow_id"]
            svc.start_execution(wid2, actor="tester")
            wf2 = _wait(svc, wid2)
            self.assertEqual(wf2["status"], "failed")
        finally:
            svc.close()


class TestRollback(unittest.TestCase):
    def test_rollback_restores_original(self):
        tmp = tempfile.mkdtemp()
        svc, base = _make_service(tmp)
        try:
            wf = svc.create_task(
                "Modify demo.txt.",
                files=["demo.txt"],
                edits=[{"path": "demo.txt", "operation": "modify", "content": "changed\n"}],
                actor="tester",
            )
            wid = wf["workflow_id"]
            svc.start_execution(wid, actor="tester")
            wf = _wait(svc, wid)
            self.assertEqual(wf["status"], "waiting_approval")
            file_appr = [a for a in wf["approvals"] if a["action"] == "apply_file_changes"][0]
            svc.approve_approval(file_appr["approval_id"], actor="tester")
            wf = _wait(svc, wid)
            self.assertEqual((base / "demo.txt").read_text(encoding="utf-8"), "changed\n")

            res = svc.rollback_workflow(wid, actor="tester", reason="oops")
            self.assertTrue(res["ok"])
            self.assertEqual((base / "demo.txt").read_text(encoding="utf-8"), "original\n")
        finally:
            svc.close()


class TestFlaskAPI(unittest.TestCase):
    def _make_app(self):
        tmp = tempfile.mkdtemp()
        base = Path(tmp)
        (base / "tests").mkdir(parents=True)
        (base / "demo.txt").write_text("original\n", encoding="utf-8")
        (base / "tests" / "test_ok.py").write_text(
            "import unittest\n\nclass DemoTest(unittest.TestCase):\n    def test_ok(self):\n        self.assertEqual(2 + 2, 4)\n\n",
            encoding="utf-8",
        )
        cfg = CoreConfig(base_dir=tmp)
        engine = NeuralCoreEngine(config=cfg)
        flask_app = create_app(engine=engine, auto_start=True)
        return flask_app, engine

    def test_pages_and_api_endpoints(self):
        flask_app, engine = self._make_app()
        try:
            client = flask_app.test_client()
            resp = client.get("/ghost-agent")
            self.assertEqual(resp.status_code, 200)

            status = client.get("/api/ghost/status")
            self.assertEqual(status.status_code, 200)
            data = status.get_json()
            self.assertTrue(data["ok"])

            create = client.post("/api/ghost/tasks", json={
                "request": "Modify demo.txt.",
                "files": ["demo.txt"],
                "edits": [{"path": "demo.txt", "operation": "modify", "content": "api test\n"}],
                "actor": "tester",
            })
            self.assertEqual(create.status_code, 201, create.get_json())
            create_data = create.get_json()
            self.assertIsNotNone(create_data.get("workflow_id"))
            wid = create_data["workflow_id"]

            listed = client.get(f"/api/ghost/workflows?limit=10")
            self.assertEqual(listed.status_code, 200)
            self.assertGreaterEqual(len(listed.get_json()["items"]), 1)

            got = client.get(f"/api/ghost/workflows/{wid}")
            self.assertEqual(got.status_code, 200)
            self.assertEqual(got.get_json()["workflow_id"], wid)

            exec_resp = client.post(f"/api/ghost/workflows/{wid}/execute", json={"actor": "tester"})
            self.assertEqual(exec_resp.status_code, 200)

            # Poll until the workflow pauses for the file-change approval.
            wf = None
            deadline = time.time() + 5.0
            while time.time() < deadline:
                wf = client.get(f"/api/ghost/workflows/{wid}").get_json()
                if wf.get("status") == "waiting_approval":
                    break
                time.sleep(0.05)
            self.assertIsNotNone(wf)
            self.assertEqual(wf["status"], "waiting_approval")

            appr = [a for a in wf["approvals"] if a["action"] == "apply_file_changes"][0]
            ap = client.post(f"/api/ghost/approvals/{appr['approval_id']}/approve", json={"actor": "tester"})
            self.assertEqual(ap.status_code, 200)

            # Poll until the resume has left the running state.
            wf2 = None
            deadline = time.time() + 8.0
            while time.time() < deadline:
                wf2 = client.get(f"/api/ghost/workflows/{wid}").get_json()
                if wf2.get("status") != "running":
                    break
                time.sleep(0.05)
            self.assertIsNotNone(wf2)
            self.assertIn(wf2["status"], ("waiting_approval", "completed", "failed"))

            al = client.get("/api/ghost/approvals")
            self.assertEqual(al.status_code, 200)
            self.assertIsInstance(al.get_json()["items"], list)
        finally:
            engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
