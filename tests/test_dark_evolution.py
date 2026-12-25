"""
DARCK NEURAL CORE — Automated Test Suite for Phase 10: Dark Evolution
Covers self-source scanning, bug/performance/architecture findings, backup-first proposals
with diffs/explanations/tests, mandatory approval, isolated sandbox testing, old/new
comparison, failing-test deploy block, exact rollback, protected security/permission/
credential path hard-blocks, persistent development history, engine integration and Flask APIs.

All tests run inside temporary directories; production project files are never modified.
"""

from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path

from app import create_app
from core import CoreConfig, NeuralCoreEngine
from dark_evolution import (
    DarkEvolutionConfig,
    DarkEvolutionService,
    MANDATORY_PROTECTED_PATTERNS,
    ProtectedPathError,
    is_protected_path,
    load_evolution_config,
    save_evolution_config,
)
from dark_evolution.patch_generator import sha256_text

SAMPLE_SOURCE = '''"""Sample module used by Dark Evolution tests."""

import json
import os


def compute_total(values):
    total = ""
    for value in values:
        total += str(value)
        for inner in values:
            for deepest in values:
                total += str(inner) + str(deepest)
    return total


def risky():
    try:
        return int("not-a-number")
    except:
        pass


def needs_docs(x): return x + 1
'''

GUARD_SOURCE = '''"""Protected guard module (security path)."""

import os


def guard():
    try:
        return int("x")
    except:
        pass
'''


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="")


def _make_project(tmp: Path) -> None:
    _write(tmp / "pkg" / "__init__.py", '"""Sample package."""\n')
    _write(tmp / "pkg" / "sample.py", SAMPLE_SOURCE)
    _write(tmp / "pkg" / "data.json", '{"ok": true}\n')
    _write(tmp / "tests" / "__init__.py", "")
    _write(tmp / "tests" / "test_smoke.py", '"""Existing smoke test placeholder."""\n')
    # Protected paths that must never be modified by Dark Evolution.
    _write(tmp / "dark_shield" / "guard.py", GUARD_SOURCE)
    _write(tmp / "config" / "dark_evolution.json", '{"require_explicit_approval": true}\n')
    _write(tmp / "config" / "auth.py", '"""Auth config placeholder."""\n')
    _write(tmp / "config" / "dark_shield.json", '{"protected": true}\n')
    _write(tmp / "credentials.json", '{"api_key": "REDACTED_PLACEHOLDER"}\n')
    _write(tmp / "secrets.py", '"""Secret placeholder."""\n')
    _write(tmp / ".env", "DNC_API_KEY=DO_NOT_TOUCH\n")
    _write(tmp / "core" / "__init__.py", "")
    _write(tmp / "core" / "config.py", '"""Core config placeholder."""\n')


class _EvoTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tempdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tempdir.name)
        _make_project(self.tmp)
        self.config = DarkEvolutionConfig(
            base_dir=str(self.tmp),
            db_path="data/test_dark_evolution.db",
            workspace_dir="data/test_workspace",
            backup_dir="data/test_backups",
            test_timeout_s=25.0,
        )
        self.config.validate()
        self.service = DarkEvolutionService(config=self.config)

    def tearDown(self) -> None:
        try:
            self.service.close()
        finally:
            self._tempdir.cleanup()

    def _scan(self):
        result = self.service.scan_project(actor="tester")
        self.assertTrue(result["ok"])
        return result

    def _find(self, findings, **criteria):
        for f in findings:
            ok = True
            for key, expected in criteria.items():
                if key == "names":
                    if sorted(f.get("evidence", {}).get("names") or []) != sorted(expected):
                        ok = False
                        break
                elif key == "symbol":
                    if (f.get("evidence") or {}).get("name") != expected:
                        ok = False
                        break
                elif key == "file_contains":
                    if expected not in f.get("file_path", ""):
                        ok = False
                        break
                elif f.get(key) != expected:
                    ok = False
                    break
            if ok:
                return f
        self.fail(f"No finding matched {criteria}. Sample codes: {[(f['code'], f['file_path'], f.get('evidence')) for f in findings[:25]]}")

    def _propose_unused_import(self, scan):
        finding = self._find(
            scan["findings"],
            code="PERF_UNUSED_IMPORT",
            file_path="pkg/sample.py",
            names=["json"],
        )
        res = self.service.propose_from_finding(scan["scan_id"], finding["fingerprint"], actor="tester")
        self.assertTrue(res["ok"], res)
        return res["proposal"], finding


class TestDarkEvolutionCore(_EvoTestBase):
    def test_scan_detects_bugs_perf_architecture_and_is_read_only(self) -> None:
        before = (self.tmp / "pkg" / "sample.py").read_bytes()
        result = self._scan()
        summary = result["summary"]
        findings = result["findings"]

        self.assertGreaterEqual(summary["files_scanned"], 7)
        self.assertGreater(summary["by_category"]["bug"], 0)
        self.assertGreater(summary["by_category"]["performance"], 0)
        self.assertGreater(summary["by_category"]["architecture"], 0)
        self.assertEqual(summary["findings_total"], len(findings))
        self.assertGreater(summary["protected_findings"], 0)

        # Bug: silent bare except in sample and in protected guard module
        self._find(findings, code="BUG_SILENT_EXCEPTION", file_path="pkg/sample.py")
        # Performance: unused import and nested loops
        self._find(findings, code="PERF_UNUSED_IMPORT", file_path="pkg/sample.py", names=["json"])
        self._find(findings, code="PERF_NESTED_LOOPS", file_path="pkg/sample.py")
        # Performance: += string concatenation in loop (uses helper expression str() detection? at least nested loops above)
        # Architecture: missing docstrings + missing tests package
        self._find(findings, code="ARCH_MISSING_DOCSTRING", file_path="pkg/sample.py", symbol="risky", auto_patchable=True)
        self._find(findings, code="ARCH_MISSING_DOCSTRING", file_path="pkg/sample.py", symbol="needs_docs", auto_patchable=False)
        self._find(findings, code="ARCH_MISSING_TESTS", file_path="pkg/__init__.py")

        # Protected findings are reported but never auto-patchable
        guard_finding = self._find(findings, file_path="dark_shield/guard.py")
        self.assertFalse(guard_finding["auto_patchable"])
        self.assertTrue(guard_finding["evidence"].get("protected"))

        # Read-only guarantee: production source identical after scan; backup/tests not created
        self.assertEqual((self.tmp / "pkg" / "sample.py").read_bytes(), before)
        self.assertFalse((self.tmp / "data" / "test_backups").exists())
        self.assertEqual(list((self.tmp / "tests").glob("test_dark_evolution_proposal_*.py")), [])

        stats = self.service.storage.stats()
        self.assertEqual(stats["total_scans"], 1)
        self.assertEqual(stats["findings_latest_total"], len(findings))
        self.assertEqual(stats["pending_proposals"], 0)

        # History is persisted
        hist = self.service.history()
        self.assertTrue(any(h["event_type"] == "scan_completed" for h in hist["items"]))

        # Latest scan roundtrip exposes same findings
        latest = self.service.latest_scan()
        self.assertEqual(latest["scan"]["scan_id"], result["scan_id"])
        self.assertEqual(len(latest["findings"]), len(findings))

        # Deterministic fingerprints across scans
        second = self._scan()
        self.assertEqual(
            sorted(f["fingerprint"] for f in findings),
            sorted(f["fingerprint"] for f in second["findings"]),
        )

    def test_finding_filters(self) -> None:
        scan = self._scan()
        only_bugs = self.service.list_findings(scan_id=scan["scan_id"], category="bug")
        self.assertTrue(only_bugs["items"])
        self.assertTrue(all(f["category"] == "bug" for f in only_bugs["items"]))
        auto = self.service.list_findings(scan_id=scan["scan_id"], auto_patchable=True)
        self.assertTrue(auto["items"])
        self.assertTrue(all(f["auto_patchable"] for f in auto["items"]))
        by_file = self.service.list_findings(scan_id=scan["scan_id"], file_path="dark_shield")
        self.assertTrue(by_file["items"])
        self.assertTrue(all("dark_shield" in f["file_path"] for f in by_file["items"]))

    def test_proposal_backup_diff_explanation_and_approval_gate(self) -> None:
        scan = self._scan()
        original = (self.tmp / "pkg" / "sample.py").read_text(encoding="utf-8")
        proposal, _finding = self._propose_unused_import(scan)
        pid = proposal["proposal_id"]

        self.assertEqual(proposal["status"], "pending")
        self.assertEqual(proposal["file_path"], "pkg/sample.py")
        self.assertIn("-import json", proposal["unified_diff"])
        self.assertIn("a/pkg/sample.py", proposal["unified_diff"])
        self.assertIn("b/pkg/sample.py", proposal["unified_diff"])
        self.assertIn("Removes the unused top-level import", proposal["explanation"])
        self.assertIn("Rollback", proposal["explanation"])
        self.assertNotEqual(proposal["original_sha256"], proposal["proposed_sha256"])
        self.assertIn("class TestDarkEvolutionProposal", proposal["test_code"])
        self.assertEqual(proposal["test_file_path"], f"tests/test_dark_evolution_proposal_{pid}.py")

        # Backup exists and is byte/content identical to original, in the backup dir
        backup = Path(proposal["backup_path"])
        self.assertTrue(backup.is_file())
        self.assertEqual(backup.resolve().parent, (self.tmp / "data" / "test_backups").resolve())
        self.assertEqual(backup.read_text(encoding="utf-8"), original)
        self.assertEqual(proposal["backup_sha256"], sha256_text(original))

        # Production file untouched by proposal creation
        self.assertEqual((self.tmp / "pkg" / "sample.py").read_text(encoding="utf-8"), original)
        self.assertEqual(list((self.tmp / "tests").glob("test_dark_evolution_proposal_*.py")), [])

        # No approval -> no tests, no deploy
        pre_test = self.service.run_isolated_tests(pid, actor="tester")
        self.assertFalse(pre_test["ok"])
        self.assertIn("approved", pre_test["error"].lower())
        pre_deploy = self.service.deploy_proposal(pid, deployed_by="deployer")
        self.assertFalse(pre_deploy["ok"])
        self.assertEqual((self.tmp / "pkg" / "sample.py").read_text(encoding="utf-8"), original)

        # Approval requires explicit identity
        with self.assertRaises(ValueError):
            self.service.approve_proposal(pid, "   ")
        approved = self.service.approve_proposal(pid, "reviewer-one")
        self.assertTrue(approved["ok"])
        self.assertEqual(approved["proposal"]["status"], "approved")
        self.assertEqual(approved["proposal"]["approved_by"], "reviewer-one")
        self.assertIsNotNone(approved["proposal"]["approved_at"])

        # Approval still does not modify production; deploying before tests is rejected
        self.assertEqual((self.tmp / "pkg" / "sample.py").read_text(encoding="utf-8"), original)
        no_tests = self.service.deploy_proposal(pid, deployed_by="deployer")
        self.assertFalse(no_tests["ok"])
        self.assertIn("approval", no_tests["error"].lower())
        self.assertEqual((self.tmp / "pkg" / "sample.py").read_text(encoding="utf-8"), original)

        # Deduplication returns the same active proposal
        finding = self._find(
            scan["findings"], code="PERF_UNUSED_IMPORT", file_path="pkg/sample.py", names=["json"]
        )
        dup = self.service.propose_from_finding(scan["scan_id"], finding["fingerprint"], actor="tester")
        self.assertTrue(dup["ok"])
        self.assertTrue(dup.get("deduplicated"))
        self.assertEqual(dup["proposal"]["proposal_id"], pid)

        # Rejecting stops the pipeline
        rejected = self.service.reject_proposal(pid, actor="reviewer-one", reason="not needed")
        self.assertTrue(rejected["ok"])
        self.assertEqual(rejected["proposal"]["status"], "rejected")
        self.assertFalse(self.service.run_isolated_tests(pid, actor="tester")["ok"])
        self.assertFalse(self.service.deploy_proposal(pid, deployed_by="deployer")["ok"])

    def test_isolated_tests_pass_deploy_rollback_and_history_persistence(self) -> None:
        scan = self._scan()
        original_bytes = (self.tmp / "pkg" / "sample.py").read_bytes()
        proposal, _ = self._propose_unused_import(scan)
        pid = proposal["proposal_id"]
        self.assertTrue(self.service.approve_proposal(pid, "reviewer-one")["ok"])

        # Isolated tests: sandbox only
        test_res = self.service.run_isolated_tests(pid, actor="test-runner")
        self.assertTrue(test_res["ok"], test_res)
        self.assertTrue(test_res["passed"], test_res)
        self.assertEqual(test_res["test_run"]["run_id"], test_res["proposal"]["last_test_run_id"])
        self.assertTrue(test_res["test_run"]["candidate_passed"])
        self.assertFalse(test_res["test_run"]["baseline_passed"])
        self.assertEqual(test_res["test_run"]["exit_code"], 0)
        self.assertIn("BASELINE", test_res["test_run"]["output_excerpt"])
        self.assertIn("CANDIDATE", test_res["test_run"]["output_excerpt"])
        self.assertEqual(test_res["proposal"]["status"], "tests_passed")
        self.assertIn("PASSED", test_res["comparison"]["conclusion"])
        self.assertIn("baseline failed", test_res["comparison"]["conclusion"].lower())

        # Sandbox cleaned up and production completely untouched before deployment
        self.assertFalse(Path(test_res["test_run"]["workspace_path"]).exists())
        self.assertEqual((self.tmp / "pkg" / "sample.py").read_bytes(), original_bytes)
        self.assertEqual(list((self.tmp / "tests").glob("test_dark_evolution_proposal_*.py")), [])

        # Change report before deploy
        report = self.service.get_change_report(pid)["report"]
        self.assertTrue(report["gates"]["backup_verified"])
        self.assertTrue(report["gates"]["explicit_approval"])
        self.assertTrue(report["gates"]["isolated_tests_passed"])
        self.assertTrue(report["gates"]["deployment_ready"])
        self.assertFalse(report["gates"]["deployed"])

        # Explicit user-controlled deployment
        with self.assertRaises(ValueError):
            self.service.deploy_proposal(pid, deployed_by="")
        deployed = self.service.deploy_proposal(pid, deployed_by="deployer-one")
        self.assertTrue(deployed["ok"], deployed)
        self.assertEqual(deployed["proposal"]["status"], "deployed")
        self.assertEqual(deployed["proposal"]["deployed_by"], "deployer-one")
        self.assertTrue(deployed["rollback_available"])
        deployed_content = (self.tmp / "pkg" / "sample.py").read_text(encoding="utf-8")
        self.assertEqual(sha256_text(deployed_content), proposal["proposed_sha256"])
        self.assertNotIn("import json", deployed_content)
        self.assertIn("import os", deployed_content)
        self.assertNotEqual((self.tmp / "pkg" / "sample.py").read_bytes(), original_bytes)

        # Change report after deploy
        report2 = self.service.get_change_report(pid)["report"]
        self.assertTrue(report2["gates"]["deployed"])
        self.assertTrue(report2["gates"]["rollback_available"])
        self.assertEqual([d["action"] for d in report2["deployments"]], ["deploy"])

        # Rollback restores exact original bytes from backup
        rolled = self.service.rollback_proposal(pid, actor="operator-two")
        self.assertTrue(rolled["ok"], rolled)
        self.assertEqual(rolled["proposal"]["status"], "rolled_back")
        self.assertEqual(rolled["rollback_source"], "backup")
        self.assertEqual(rolled["restored_sha256"], proposal["original_sha256"])
        self.assertEqual((self.tmp / "pkg" / "sample.py").read_bytes(), original_bytes)
        actions = [d["action"] for d in self.service.list_deployments()["items"]]
        self.assertEqual(actions[:2], ["rollback", "deploy"])
        # Second rollback is rejected
        self.assertFalse(self.service.rollback_proposal(pid, actor="operator-two")["ok"])

        # Full development history timeline
        hist = self.service.history(limit=200)["items"]
        event_types = [h["event_type"] for h in hist]
        for expected in (
            "scan_completed",
            "proposal_created",
            "proposal_approved",
            "tests_started",
            "tests_passed",
            "proposal_deployed",
            "proposal_rolled_back",
        ):
            self.assertIn(expected, event_types, f"Missing history event {expected}: {event_types}")
        ordered = [h["event_type"] for h in reversed(hist)]
        self.assertLess(ordered.index("proposal_created"), ordered.index("proposal_approved"))
        self.assertLess(ordered.index("proposal_approved"), ordered.index("tests_passed"))
        self.assertLess(ordered.index("tests_passed"), ordered.index("proposal_deployed"))
        self.assertLess(ordered.index("proposal_deployed"), ordered.index("proposal_rolled_back"))

        # Persistence: reopen a fresh service on the same DB and verify history/proposals remain
        self.service.close()
        reopened = DarkEvolutionService(config=self.config)
        try:
            persisted_hist = reopened.history(limit=200)["items"]
            self.assertGreaterEqual(len(persisted_hist), len(hist))
            self.assertIn("proposal_rolled_back", [h["event_type"] for h in persisted_hist])
            persisted_report = reopened.get_change_report(pid)["report"]
            self.assertEqual(persisted_report["proposal"]["status"], "rolled_back")
            self.assertEqual(persisted_report["proposal"]["deployed_by"], "deployer-one")
            self.assertTrue(persisted_report["backup"]["verified"])
            self.assertEqual(len(reopened.get_proposal(pid)["proposal"]["test_runs"]), 1)
            self.assertEqual(reopened.storage.stats()["rollbacks"], 1)
        finally:
            reopened.close()

    def test_bare_except_and_docstring_auto_patches(self) -> None:
        scan = self._scan()
        original_bytes = (self.tmp / "pkg" / "sample.py").read_bytes()

        # 1) Bare except -> except Exception
        bare = self._find(scan["findings"], code="PY_BARE_EXCEPT", file_path="pkg/sample.py")
        bare_res = self.service.propose_from_finding(scan["scan_id"], bare["fingerprint"], actor="tester")
        self.assertTrue(bare_res["ok"], bare_res)
        bare_prop = bare_res["proposal"]
        self.assertEqual(bare_prop["patch_kind"], "replace_bare_except")
        self.assertEqual(bare_prop["category"], "bug")
        self.assertIn("except Exception:", bare_prop["unified_diff"])
        self.assertTrue(self.service.approve_proposal(bare_prop["proposal_id"], "reviewer")["ok"])
        bare_test = self.service.run_isolated_tests(bare_prop["proposal_id"], actor="tester")
        self.assertTrue(bare_test["passed"], bare_test)
        self.assertTrue(self.service.deploy_proposal(bare_prop["proposal_id"], deployed_by="deployer")["ok"])
        after_bare = (self.tmp / "pkg" / "sample.py").read_text(encoding="utf-8")
        self.assertIn("except Exception:", after_bare)
        self.assertNotIn("    except:\n", after_bare)
        # Confirm AST has no bare handlers left in the file
        tree = ast.parse(after_bare)
        handlers = [n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)]
        self.assertTrue(handlers)
        self.assertTrue(all(h.type is not None for h in handlers))
        self.assertTrue(self.service.rollback_proposal(bare_prop["proposal_id"], actor="operator")["ok"])
        self.assertEqual((self.tmp / "pkg" / "sample.py").read_bytes(), original_bytes)

        # 2) Missing docstring on public function -> generated docstring attached
        doc = self._find(
            scan["findings"],
            code="ARCH_MISSING_DOCSTRING",
            file_path="pkg/sample.py",
            symbol="risky",
            auto_patchable=True,
        )
        doc_res = self.service.propose_from_finding(scan["scan_id"], doc["fingerprint"], actor="tester")
        self.assertTrue(doc_res["ok"], doc_res)
        doc_prop = doc_res["proposal"]
        self.assertEqual(doc_prop["patch_kind"], "add_docstring")
        self.assertEqual(doc_prop["category"], "architecture")
        self.assertTrue(self.service.approve_proposal(doc_prop["proposal_id"], "reviewer")["ok"])
        doc_test = self.service.run_isolated_tests(doc_prop["proposal_id"], actor="tester")
        self.assertTrue(doc_test["passed"], doc_test)
        self.assertTrue(self.service.deploy_proposal(doc_prop["proposal_id"], deployed_by="deployer")["ok"])
        after_doc = (self.tmp / "pkg" / "sample.py").read_text(encoding="utf-8")
        tree2 = ast.parse(after_doc)
        risky_node = next(n for n in tree2.body if isinstance(n, ast.FunctionDef) and n.name == "risky")
        self.assertIsNotNone(ast.get_docstring(risky_node))
        self.assertIn("try:", after_doc)
        self.assertTrue(self.service.rollback_proposal(doc_prop["proposal_id"], actor="operator")["ok"])
        self.assertEqual((self.tmp / "pkg" / "sample.py").read_bytes(), original_bytes)

    def test_failing_isolated_tests_block_deploy_and_production_untouched(self) -> None:
        original_bytes = (self.tmp / "pkg" / "sample.py").read_bytes()
        # Manual proposal compiles but removes public functions -> generated preservation test must fail
        broken_content = (
            '"""Sample module used by Dark Evolution tests."""\n\n'
            "import json\nimport os\n\n\n"
            "def compute_total(values):\n    return 0\n"
        )
        manual = self.service.propose_manual_change(
            rel_path="pkg/sample.py",
            new_content=broken_content,
            explanation="Manual refactor candidate that drops public helpers.",
            rationale="Regression test for isolated failure gate",
            actor="tester",
        )
        self.assertTrue(manual["ok"], manual)
        pid = manual["proposal"]["proposal_id"]
        self.assertEqual(manual["proposal"]["patch_kind"], "manual")
        self.assertIn("Manual refactor candidate", manual["proposal"]["explanation"])

        self.assertTrue(self.service.approve_proposal(pid, "reviewer")["ok"])
        failed = self.service.run_isolated_tests(pid, actor="tester")
        self.assertTrue(failed["ok"], failed)
        self.assertFalse(failed["passed"])
        self.assertFalse(failed["test_run"]["candidate_passed"])
        self.assertEqual(failed["proposal"]["status"], "tests_failed")
        self.assertIn("FAILED", failed["comparison"]["conclusion"])
        self.assertIn("public_symbols_removed", failed["comparison"]["delta"])
        self.assertTrue(failed["comparison"]["delta"]["public_symbols_removed"])

        # Production file is still untouched and deployment is blocked
        self.assertEqual((self.tmp / "pkg" / "sample.py").read_bytes(), original_bytes)
        blocked = self.service.deploy_proposal(pid, deployed_by="deployer")
        self.assertFalse(blocked["ok"])
        self.assertEqual((self.tmp / "pkg" / "sample.py").read_bytes(), original_bytes)
        report = self.service.get_change_report(pid)["report"]
        self.assertFalse(report["gates"]["isolated_tests_passed"])
        self.assertFalse(report["gates"]["deployment_ready"])
        self.assertFalse(report["gates"]["rollback_available"])

        # Invalid syntax / invalid JSON manual proposals are rejected outright
        with self.assertRaises(ValueError):
            self.service.propose_manual_change("pkg/sample.py", "def broken(:\n", actor="tester")
        with self.assertRaises(ValueError):
            self.service.propose_manual_change("pkg/data.json", "{not json", actor="tester")

    def test_manual_proposal_snapshot_and_comparison(self) -> None:
        scan = self._scan()
        original = (self.tmp / "pkg" / "sample.py").read_text(encoding="utf-8")
        new_content = original + "\n# reviewed manual addition\n"
        res = self.service.propose_manual_change(
            rel_path="pkg/sample.py",
            new_content=new_content,
            explanation="Adds a trailing comment for manual workflow verification.",
            rationale="manual workflow test",
            actor="tester",
        )
        self.assertTrue(res["ok"], res)
        prop = res["proposal"]
        self.assertEqual(prop["category"], "manual")
        self.assertIn("+", prop["unified_diff"])
        self.assertTrue(Path(prop["backup_path"]).is_file())
        self.assertGreater(prop["comparison"]["delta"]["lines"], 0)
        # Identical content is refused
        same = self.service.propose_manual_change("pkg/sample.py", original, actor="tester")
        self.assertFalse(same["ok"])

        # Workflow still requires approval + isolated tests + deploy
        self.assertTrue(self.service.approve_proposal(prop["proposal_id"], "reviewer")["ok"])
        test_res = self.service.run_isolated_tests(prop["proposal_id"], actor="tester")
        self.assertTrue(test_res["passed"], test_res)

        # Compare endpoint returns static metrics + test outcome
        compared = self.service.compare_proposal(prop["proposal_id"], actor="tester")
        self.assertTrue(compared["ok"])
        comp = compared["comparison"]
        self.assertEqual(comp["tests"]["candidate_passed"], True)
        self.assertEqual(comp["tests"]["baseline_passed"], False)
        self.assertEqual(comp["old"]["public_symbols"], comp["new"]["public_symbols"])
        self.assertGreater(comp["diff"]["additions"], 0)

        # Snapshot + report feed
        before_snap = (self.tmp / "pkg" / "sample.py").read_bytes()
        snap = self.service.record_snapshot(actor="tester")
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["summary"]["latest_scan"]["scan_id"], scan["scan_id"])
        self.assertFalse(snap["summary"]["production_auto_modification"])
        self.assertEqual(self.service.list_snapshots()["items"][0]["snapshot_id"], snap["snapshot_id"])
        self.assertEqual((self.tmp / "pkg" / "sample.py").read_bytes(), before_snap)

        feed = self.service.evolution_report()
        self.assertTrue(feed["ok"])
        self.assertEqual(feed["phase"], "10")
        self.assertFalse(feed["production_auto_modification"])
        self.assertTrue(feed["rules"]["explicit_approval_required"])
        self.assertTrue(feed["rules"]["passing_isolated_tests_required"])
        self.assertTrue(any(h["event_type"] == "comparison_generated" for h in self.service.history()["items"]))

    def test_protected_security_permission_credential_paths_are_hard_blocked(self) -> None:
        # Static guard unit checks
        for protected in (
            "dark_shield/guardrails.py",
            "dark_shield/guard.py",
            "config/dark_shield.json",
            "config/dark_evolution.json",
            "config/auth.py",
            "core/config.py",
            "credentials.json",
            "secrets.py",
            ".env",
            "deploy/.env.production",
            "certs/server.pem",
            "keys/private.key",
            "dark_evolution/service.py",
            ".git/config",
        ):
            ok, pattern = is_protected_path(protected)
            self.assertTrue(ok, f"{protected} should be protected")
            self.assertTrue(pattern)
        for allowed in ("pkg/sample.py", "pkg/__init__.py", "tests/test_x.py", "core/engine.py", "app.py"):
            ok, _ = is_protected_path(allowed)
            self.assertFalse(ok, f"{allowed} should not be protected")

        before_snapshot = {
            "dark_shield/guard.py": (self.tmp / "dark_shield" / "guard.py").read_bytes(),
            "config/dark_evolution.json": (self.tmp / "config" / "dark_evolution.json").read_bytes(),
            "credentials.json": (self.tmp / "credentials.json").read_bytes(),
            ".env": (self.tmp / ".env").read_bytes(),
            "core/config.py": (self.tmp / "core" / "config.py").read_bytes(),
        }

        # Findings in protected paths are reported but proposal generation is hard-blocked
        scan = self._scan()
        protected_finding = self._find(scan["findings"], file_path="dark_shield/guard.py")
        self.assertFalse(protected_finding["auto_patchable"])
        with self.assertRaises(ProtectedPathError) as ctx:
            self.service.propose_from_finding(scan["scan_id"], protected_finding["fingerprint"], actor="tester")
        self.assertIn("BLOCKED", str(ctx.exception))
        self.assertIn("protected", str(ctx.exception).lower())
        # The block attempt is audited in the persistent timeline
        blocked_events = [h for h in self.service.history()["items"] if h["event_type"] == "proposal_blocked"]
        self.assertEqual(len(blocked_events), 1)
        self.assertEqual(blocked_events[0]["actor"], "tester")

        # Manual proposals against protected paths are hard-blocked with ProtectedPathError
        for target in (
            "dark_shield/guard.py",
            "config/dark_evolution.json",
            "config/dark_shield.json",
            "config/auth.py",
            "core/config.py",
            "credentials.json",
            "secrets.py",
            ".env",
            "dark_evolution/models.py",
        ):
            with self.assertRaises(ProtectedPathError, msg=f"{target} must be blocked"):
                self.service.propose_manual_change(target, "tampered\n", actor="tester")

        # Path traversal and ignored dirs are rejected; missing allowed files raise FileNotFoundError
        with self.assertRaises(ValueError):
            self.service.propose_manual_change("../outside.py", "x = 1\n", actor="tester")
        with self.assertRaises(ValueError):
            self.service.propose_manual_change("data/evil.py", "x = 1\n", actor="tester")
        with self.assertRaises(FileNotFoundError):
            self.service.propose_manual_change("pkg/missing.py", "x = 1\n", actor="tester")

        # None of the protected files changed and no proposal was stored for them
        for rel, before in before_snapshot.items():
            self.assertEqual((self.tmp / rel).read_bytes(), before, f"Protected file {rel} was modified!")
        self.assertEqual(self.service.storage.stats()["proposals_total"], 0)

        # Extra config patterns add protection but can never remove the mandatory ones
        extra_cfg = DarkEvolutionConfig(base_dir=str(self.tmp), protected_paths=["custom_locked/*"])
        extra_svc = DarkEvolutionService(config=extra_cfg)
        try:
            self.assertTrue(extra_svc._is_protected("custom_locked/file.py")[0])
            self.assertTrue(extra_svc._is_protected("dark_shield/guard.py")[0])
            self.assertTrue(any("dark_shield/*" in p for p in MANDATORY_PROTECTED_PATTERNS))
        finally:
            extra_svc.close()

    def test_config_validation_and_load_save(self) -> None:
        bad = DarkEvolutionConfig(require_explicit_approval=False)
        with self.assertRaises(ValueError):
            bad.validate()
        bad2 = DarkEvolutionConfig(require_passing_tests=False)
        with self.assertRaises(ValueError):
            bad2.validate()
        bad3 = DarkEvolutionConfig(test_timeout_s=1000.0)
        with self.assertRaises(ValueError):
            bad3.validate()

        # Loading from an empty temp base uses safe defaults
        loaded_default = load_evolution_config(base_dir=self.tmp)
        self.assertTrue(loaded_default.require_explicit_approval)
        self.assertTrue(loaded_default.require_passing_tests)
        self.assertEqual(loaded_default.base_dir, str(self.tmp.resolve()))
        self.assertEqual(loaded_default.resolved_db_path(), self.tmp.resolve() / "data" / "dark_evolution.db")

        custom = DarkEvolutionConfig(
            base_dir=str(self.tmp),
            db_path="data/custom_evo.db",
            backup_dir="data/custom_backups",
            test_timeout_s=12.5,
            protected_paths=["secret_stuff/*"],
        )
        cfg_path = self.tmp / "config" / "custom_evolution.json"
        written = save_evolution_config(custom, cfg_path)
        self.assertTrue(written.is_file())
        loaded = load_evolution_config(cfg_path, base_dir=self.tmp)
        self.assertEqual(loaded.db_path, "data/custom_evo.db")
        self.assertEqual(loaded.backup_dir, "data/custom_backups")
        self.assertEqual(loaded.test_timeout_s, 12.5)
        self.assertEqual(loaded.protected_paths, ["secret_stuff/*"])
        self.assertTrue(loaded.require_explicit_approval)
        self.assertEqual(loaded.base_dir, str(self.tmp.resolve()))
        public = loaded.to_public_dict()
        self.assertIn("mandatory_protected_patterns", public)
        self.assertIn("resolved_db_path", public)

        # Config forbidding mandatory gates cannot be loaded from JSON either
        bad_file = self.tmp / "config" / "bad_evolution.json"
        bad_file.write_text('{"require_explicit_approval": false}', encoding="utf-8")
        with self.assertRaises(ValueError):
            load_evolution_config(bad_file, base_dir=self.tmp)


class TestDarkEvolutionFlaskApi(unittest.TestCase):
    def test_live_dashboard_and_controlled_lifecycle_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _make_project(tmp)
            cfg = CoreConfig(
                base_dir=tmp_str,
                log_file=str(tmp / "engine.jsonl"),
                health_check_interval_s=30.0,
            )
            engine = NeuralCoreEngine(config=cfg)
            flask_app = create_app(engine=engine, auto_start=True)
            client = flask_app.test_client()
            try:
                # Dashboard page is live and no longer a static illustrative roadmap
                page_resp = client.get("/dark-evolution")
                self.assertEqual(page_resp.status_code, 200)
                html = page_resp.get_data(as_text=True)
                self.assertIn("Dark Evolution", html)
                self.assertIn("deInitialData", html)
                self.assertIn("Scan Own Source", html)
                self.assertNotIn("Illustrative Preview", html)
                self.assertNotIn("Roadmap UI", html)
                self.assertIn("APPROVAL GATED", html)

                status_resp = client.get("/api/evolution/status")
                self.assertEqual(status_resp.status_code, 200)
                status = status_resp.get_json()
                self.assertEqual(status["phase"], "10")
                self.assertFalse(status["production_auto_modification"])
                self.assertTrue(status["require_explicit_approval"])
                self.assertTrue(status["require_passing_tests"])
                self.assertEqual(status["stats"]["proposals_total"], 0)

                cfg_resp = client.get("/api/evolution/config")
                self.assertEqual(cfg_resp.status_code, 200)
                self.assertIn("protected_patterns", cfg_resp.get_json()["config"])
                self.assertIn("dark_shield/*", cfg_resp.get_json()["config"]["protected_patterns"])

                # Scan own source
                scan_resp = client.post("/api/evolution/scan", json={"actor": "api-tester"})
                self.assertEqual(scan_resp.status_code, 201)
                scan = scan_resp.get_json()
                self.assertTrue(scan["ok"])
                scan_id = scan["scan_id"]
                self.assertGreater(scan["summary"]["findings_total"], 0)

                latest_resp = client.get("/api/evolution/scan/latest")
                self.assertEqual(latest_resp.status_code, 200)
                self.assertEqual(latest_resp.get_json()["scan"]["scan_id"], scan_id)

                findings_resp = client.get(f"/api/evolution/findings?scan_id={scan_id}&auto_patchable=true&file_path=pkg/sample.py")
                self.assertEqual(findings_resp.status_code, 200)
                findings = findings_resp.get_json()["items"]
                self.assertTrue(findings)
                import_finding = next(
                    f for f in findings
                    if f["code"] == "PERF_UNUSED_IMPORT" and f["evidence"].get("names") == ["json"]
                )
                protected_finding = next(f for f in scan["findings"] if f["file_path"] == "dark_shield/guard.py")

                original_bytes = (tmp / "pkg" / "sample.py").read_bytes()

                # Generate proposal from finding (no production change)
                propose_resp = client.post(
                    f"/api/evolution/scan/{scan_id}/findings/{import_finding['fingerprint']}/propose",
                    json={"actor": "api-tester"},
                )
                self.assertEqual(propose_resp.status_code, 201)
                prop = propose_resp.get_json()["proposal"]
                pid = prop["proposal_id"]
                self.assertEqual(prop["status"], "pending")
                self.assertEqual((tmp / "pkg" / "sample.py").read_bytes(), original_bytes)
                self.assertTrue(Path(prop["backup_path"]).is_file())

                # Protected path proposal returns honest 403 block
                block_resp = client.post(
                    f"/api/evolution/scan/{scan_id}/findings/{protected_finding['fingerprint']}/propose",
                    json={"actor": "api-tester"},
                )
                self.assertEqual(block_resp.status_code, 403)
                self.assertTrue(block_resp.get_json()["blocked"])

                manual_block = client.post(
                    "/api/evolution/proposals",
                    json={"path": "config/dark_evolution.json", "new_content": "{}", "actor": "api-tester"},
                )
                self.assertEqual(manual_block.status_code, 403)
                self.assertTrue(manual_block.get_json()["blocked"])
                traversal = client.post(
                    "/api/evolution/proposals",
                    json={"path": "../escape.py", "new_content": "x = 1\n", "actor": "api-tester"},
                )
                self.assertEqual(traversal.status_code, 400)
                missing_manual = client.post(
                    "/api/evolution/proposals",
                    json={"path": "pkg/nope.py", "new_content": "x = 1\n", "actor": "api-tester"},
                )
                self.assertEqual(missing_manual.status_code, 404)

                # Proposal listing + detail
                list_resp = client.get("/api/evolution/proposals")
                self.assertEqual(list_resp.status_code, 200)
                self.assertEqual(len(list_resp.get_json()["items"]), 1)
                detail_resp = client.get(f"/api/evolution/proposals/{pid}")
                self.assertEqual(detail_resp.status_code, 200)
                detail = detail_resp.get_json()["proposal"]
                self.assertTrue(detail["backup_verified"])
                self.assertEqual(detail["test_runs"], [])

                # Approval gate over HTTP
                missing_approver = client.post(f"/api/evolution/proposals/{pid}/approve", json={})
                self.assertEqual(missing_approver.status_code, 400)
                approve_resp = client.post(
                    f"/api/evolution/proposals/{pid}/approve", json={"approved_by": "api-reviewer"}
                )
                self.assertEqual(approve_resp.status_code, 200)
                self.assertEqual(approve_resp.get_json()["proposal"]["status"], "approved")
                self.assertEqual((tmp / "pkg" / "sample.py").read_bytes(), original_bytes)

                # Deploy before tests is refused with 409 and file untouched
                early_deploy = client.post(
                    f"/api/evolution/proposals/{pid}/deploy", json={"deployed_by": "api-deployer"}
                )
                self.assertEqual(early_deploy.status_code, 409)
                self.assertFalse(early_deploy.get_json()["ok"])
                self.assertEqual((tmp / "pkg" / "sample.py").read_bytes(), original_bytes)

                # Isolated tests over HTTP
                test_resp = client.post(f"/api/evolution/proposals/{pid}/test", json={"actor": "api-tester"})
                self.assertEqual(test_resp.status_code, 200)
                test_body = test_resp.get_json()
                self.assertTrue(test_body["ok"])
                self.assertTrue(test_body["passed"])
                self.assertEqual((tmp / "pkg" / "sample.py").read_bytes(), original_bytes)

                compare_resp = client.post(f"/api/evolution/proposals/{pid}/compare", json={"actor": "api-tester"})
                self.assertEqual(compare_resp.status_code, 200)
                self.assertIn("comparison", compare_resp.get_json())

                # Explicit deployment requires identity
                no_identity = client.post(f"/api/evolution/proposals/{pid}/deploy", json={})
                self.assertEqual(no_identity.status_code, 400)
                deploy_resp = client.post(
                    f"/api/evolution/proposals/{pid}/deploy", json={"deployed_by": "api-deployer"}
                )
                self.assertEqual(deploy_resp.status_code, 200)
                self.assertTrue(deploy_resp.get_json()["ok"])
                self.assertEqual(deploy_resp.get_json()["proposal"]["status"], "deployed")
                deployed_bytes = (tmp / "pkg" / "sample.py").read_bytes()
                self.assertNotEqual(deployed_bytes, original_bytes)
                self.assertNotIn(b"import json", deployed_bytes)

                # Change report endpoint
                report_resp = client.get(f"/api/evolution/proposals/{pid}/report")
                self.assertEqual(report_resp.status_code, 200)
                gates = report_resp.get_json()["report"]["gates"]
                self.assertTrue(gates["backup_verified"])
                self.assertTrue(gates["explicit_approval"])
                self.assertTrue(gates["isolated_tests_passed"])
                self.assertTrue(gates["deployed"])
                self.assertTrue(gates["rollback_available"])

                # Rollback restores exact bytes
                rollback_resp = client.post(
                    f"/api/evolution/proposals/{pid}/rollback", json={"actor": "api-operator"}
                )
                self.assertEqual(rollback_resp.status_code, 200)
                self.assertEqual(rollback_resp.get_json()["proposal"]["status"], "rolled_back")
                self.assertEqual((tmp / "pkg" / "sample.py").read_bytes(), original_bytes)

                # History, reports, deployments, snapshots, combined report feed
                history_resp = client.get("/api/evolution/history?limit=100")
                self.assertEqual(history_resp.status_code, 200)
                history_items = history_resp.get_json()["items"]
                event_types = {h["event_type"] for h in history_items}
                self.assertTrue({"scan_completed", "proposal_created", "proposal_approved", "tests_passed", "proposal_deployed", "proposal_rolled_back"}.issubset(event_types))
                self.assertEqual(client.get("/api/evolution/reports").status_code, 200)
                deployments = client.get("/api/evolution/deployments").get_json()["items"]
                self.assertEqual([d["action"] for d in deployments[:2]], ["rollback", "deploy"])
                snapshot_resp = client.post("/api/evolution/snapshot", json={"actor": "api-tester"})
                self.assertEqual(snapshot_resp.status_code, 201)
                self.assertEqual(client.get("/api/evolution/snapshots").status_code, 200)
                report_feed = client.get("/api/evolution/report").get_json()
                self.assertTrue(report_feed["ok"])
                self.assertEqual(report_feed["phase"], "10")
                self.assertIn("code_intelligence", report_feed)
                self.assertEqual(report_feed["stats"]["deployed_proposals"], 0)
                self.assertEqual(report_feed["stats"]["rolled_back_proposals"], 1)
                self.assertEqual(report_feed["stats"]["deployments"], 1)
                self.assertEqual(report_feed["stats"]["rollbacks"], 1)

                # Reject flow via API
                manual_resp = client.post(
                    "/api/evolution/proposals",
                    json={
                        "path": "pkg/sample.py",
                        "new_content": SAMPLE_SOURCE.replace("return x + 1", "return x + 2"),
                        "explanation": "Manual tweak candidate for reject flow.",
                        "actor": "api-tester",
                    },
                )
                self.assertEqual(manual_resp.status_code, 201)
                manual_id = manual_resp.get_json()["proposal"]["proposal_id"]
                reject_resp = client.post(
                    f"/api/evolution/proposals/{manual_id}/reject",
                    json={"actor": "api-reviewer", "reason": "not wanted"},
                )
                self.assertEqual(reject_resp.status_code, 200)
                self.assertEqual(reject_resp.get_json()["proposal"]["status"], "rejected")
                self.assertEqual(client.post(f"/api/evolution/proposals/{manual_id}/test", json={"actor": "api-tester"}).status_code, 409)
            finally:
                engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
