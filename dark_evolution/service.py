"""
DARCK NEURAL CORE — Dark Evolution Service (Phase 10)
Controlled self-improvement proposal system.

Mandatory workflow (never bypassed):
  scan own source (read-only) -> findings -> proposed patch + explanation + backup + diff
  -> explicit user approval -> isolated sandbox tests -> old/new comparison
  -> explicit user-controlled deployment -> verified rollback from backup.

The service NEVER modifies production source files except inside ``deploy_proposal`` and
``rollback_proposal``. Security rules, permissions, config and credential paths are
hard-blocked via ``MANDATORY_PROTECTED_PATTERNS`` regardless of user configuration.
"""

from __future__ import annotations

import functools
import json
import os
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.event_bus import EventBus
from core.logging_system import StructuredLogger

from .analyzers import analyze_project
from .isolated import compare_sources, run_isolated_tests as run_in_sandbox
from .models import (
    DarkEvolutionConfig,
    EvolutionProposal,
    MANDATORY_PROTECTED_PATTERNS,
    ProtectedPathError,
    is_protected_path,
    load_evolution_config,
    utc_now_iso,
)
from .patch_generator import (
    generate_auto_patch,
    generate_patch_test,
    generated_test_filename,
    manual_explanation,
    sha256_text,
    unified_diff_for,
)
from .storage import DarkEvolutionStorage

_DEDUPE_STATUSES = ("pending", "approved", "tests_passed", "tests_failed")


def _read_exact(path: Path) -> str:
    """Read UTF-8 text without universal-newline translation (preserves exact line endings)."""
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
        return fh.read()


def _write_exact(path: Path, text: str) -> None:
    """Write UTF-8 text without newline translation (byte-faithful for the stored text)."""
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def _serialized(method):
    """Serialize mutating service operations with the re-entrant service lock."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper


class DarkEvolutionService:
    """Approval-gated, backup-first, isolated-tested self-improvement proposal service."""

    def __init__(
        self,
        config: Optional[DarkEvolutionConfig] = None,
        storage: Optional[DarkEvolutionStorage] = None,
        event_bus: Optional[EventBus] = None,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.config = config or load_evolution_config()
        self.config.validate()
        self.base_dir = Path(self.config.base_dir).resolve()
        self.storage = storage if storage is not None else DarkEvolutionStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.event_bus = event_bus
        self.logger = logger

    def close(self) -> None:
        if self._owns_storage:
            self.storage.close()

    # ------------------------------------------------------------------
    # Logging / events / persistent history helpers
    # ------------------------------------------------------------------

    def _log(self, level: str, message: str, error: Optional[BaseException] = None, **ctx: Any) -> None:
        if self.logger is not None:
            self.logger.log(level, "dark_evolution", message, context=ctx, error=error)

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        if self.event_bus is not None:
            self.event_bus.publish(topic, payload, source="dark_evolution")

    def _record(
        self,
        event_type: str,
        summary: str,
        actor: str = "operator",
        proposal_id: Optional[int] = None,
        details: Optional[Dict[str, Any]] = None,
        finding_fingerprint: str = "",
        make_report: bool = True,
    ) -> None:
        """Append an entry to the persistent development history (and change report feed)."""
        who = (actor or "").strip() or "operator"
        clean_details = details or {}
        self.storage.add_history(
            event_type=event_type,
            summary=summary,
            details=clean_details,
            actor=who,
            proposal_id=proposal_id,
            finding_fingerprint=finding_fingerprint,
        )
        if make_report:
            self.storage.add_report(
                proposal_id=proposal_id,
                event_type=event_type,
                summary=summary,
                details=clean_details,
                actor=who,
            )

    # ------------------------------------------------------------------
    # Path safety & protected security/governance guard
    # ------------------------------------------------------------------

    def _is_protected(self, rel_path: str) -> Tuple[bool, str]:
        return is_protected_path(rel_path, self.config.protected_paths)

    def _rel(self, path: Path) -> str:
        return path.resolve().relative_to(self.base_dir).as_posix()

    def _resolve_safe_path(self, rel_path: str, allow_protected: bool = False) -> Path:
        raw = str(rel_path or "").strip().replace("\\", "/")
        if not raw:
            raise ValueError("File path is required.")
        candidate = (self.base_dir / raw).resolve()
        try:
            rel = candidate.relative_to(self.base_dir).as_posix()
        except ValueError as exc:
            raise ValueError(f"Path '{rel_path}' escapes the project root and is blocked.") from exc
        if candidate.is_dir():
            raise ValueError(f"Path '{rel_path}' is a directory, not a source file.")
        for part in Path(rel).parts:
            if part in self.config.ignored_dirs:
                raise ValueError(f"Path '{rel_path}' is inside ignored directory '{part}'.")
        if not allow_protected:
            protected, pattern = self._is_protected(rel)
            if protected:
                raise ProtectedPathError(
                    f"BLOCKED: '{rel}' is a protected security/permission/configuration path "
                    f"(matched '{pattern}'). Dark Evolution may never modify security rules, "
                    "permissions, configuration or credentials automatically."
                )
        return candidate

    def _read_source(self, rel_path: str, allow_protected: bool = False) -> Tuple[str, Path, str]:
        path = self._resolve_safe_path(rel_path, allow_protected=allow_protected)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"Source file '{rel_path}' not found.")
        size = path.stat().st_size
        if size > self.config.max_file_bytes:
            raise ValueError(
                f"File '{rel_path}' exceeds max_file_bytes ({size} > {self.config.max_file_bytes})."
            )
        content = _read_exact(path)
        return self._rel(path), path, content

    def _create_backup(self, rel: str, original: str) -> Path:
        backup_dir = self.config.resolved_backup_dir()
        backup_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        safe_rel = rel.replace("/", "__")
        target = backup_dir / f"{safe_rel}.{ts}.{uuid.uuid4().hex[:6]}.bak"
        _write_exact(target, original)
        return target

    @staticmethod
    def _backup_sha(backup_path: str) -> Optional[str]:
        if not backup_path:
            return None
        p = Path(backup_path)
        if not p.is_file():
            return None
        try:
            return sha256_text(_read_exact(p))
        except OSError:
            return None

    # ------------------------------------------------------------------
    # Status & scanning
    # ------------------------------------------------------------------

    def status(self) -> Dict[str, Any]:
        stats = self.storage.stats()
        latest = self.storage.latest_scan()
        return {
            "ok": True,
            "phase": "10",
            "display_name": "Dark Evolution",
            "mode": "controlled_self_improvement_proposals",
            "production_auto_modification": False,
            "require_explicit_approval": True,
            "require_passing_tests": True,
            "workflow": [
                "scan_source",
                "finding",
                "proposal_with_backup_and_diff",
                "explicit_user_approval",
                "isolated_sandbox_tests",
                "old_vs_new_comparison",
                "explicit_user_deploy",
                "verified_rollback",
            ],
            "protected_path_patterns": list(MANDATORY_PROTECTED_PATTERNS) + list(self.config.protected_paths),
            "config": self.config.to_public_dict(),
            "stats": stats,
            "latest_scan": (
                {"scan_id": latest["scan_id"], "summary": latest["summary"], "created_at": latest["created_at"]}
                if latest is not None
                else None
            ),
        }

    @_serialized
    def scan_project(self, actor: str = "operator") -> Dict[str, Any]:
        """Read-only analysis of the project's own source; persists findings and history."""
        who = (actor or "").strip() or "operator"
        result = analyze_project(self.base_dir, self.config, self._is_protected)
        summary: Dict[str, Any] = dict(result["summary"])
        summary["policy"] = {
            "auto_modification": False,
            "protected_patterns": len(MANDATORY_PROTECTED_PATTERNS) + len(self.config.protected_paths),
            "findings_are_proposals_only": True,
        }
        summary["generated_at"] = utc_now_iso()
        scan_id = self.storage.add_scan(summary, actor=who)
        findings: List[Dict[str, Any]] = result["findings"]
        self.storage.add_findings(scan_id, findings)
        cats = summary["by_category"]
        self._record(
            "scan_completed",
            (
                f"Source scan #{scan_id}: {summary['files_scanned']} files, {summary['findings_total']} findings "
                f"({cats['bug']} bug · {cats['performance']} performance · {cats['architecture']} architecture · "
                f"{summary['auto_patchable']} auto-patchable). Read-only — no file modified."
            ),
            actor=who,
            details={
                "scan_id": scan_id,
                "files_scanned": summary["files_scanned"],
                "findings_total": summary["findings_total"],
                "by_category": cats,
                "by_severity": summary["by_severity"],
                "auto_patchable": summary["auto_patchable"],
                "protected_findings": summary["protected_findings"],
            },
        )
        self._emit("dark_evolution.scan_completed", {"scan_id": scan_id, "findings_total": len(findings)})
        self._log("INFO", f"Dark Evolution scan #{scan_id} finished with {len(findings)} findings")
        return {"ok": True, "scan_id": scan_id, "summary": summary, "findings": findings}

    def latest_scan(self) -> Dict[str, Any]:
        scan = self.storage.latest_scan()
        if scan is None:
            return {"ok": True, "scan": None, "findings": []}
        findings = self.storage.list_findings(scan["scan_id"], limit=self.config.max_findings_per_scan)
        return {"ok": True, "scan": scan, "findings": findings}

    def list_findings(
        self,
        scan_id: Optional[int] = None,
        category: Optional[str] = None,
        severity: Optional[str] = None,
        file_path: Optional[str] = None,
        auto_patchable: Optional[bool] = None,
        limit: int = 500,
    ) -> Dict[str, Any]:
        if scan_id is None:
            scan = self.storage.latest_scan()
            if scan is None:
                return {"ok": True, "scan_id": None, "items": []}
            scan_id = int(scan["scan_id"])
        items = self.storage.list_findings(
            scan_id,
            category=category or None,
            severity=severity or None,
            file_path=file_path or None,
            auto_patchable=auto_patchable,
            limit=limit,
        )
        return {"ok": True, "scan_id": scan_id, "items": items}

    # ------------------------------------------------------------------
    # Proposal creation (backup + diff + explanation + generated tests)
    # ------------------------------------------------------------------

    def _finalize_proposal(
        self,
        proposal: EvolutionProposal,
        original: str,
        proposed: str,
        evidence: Dict[str, Any],
        actor: str,
        summary_verb: str,
    ) -> Dict[str, Any]:
        """Attach generated test code + static comparison after the proposal row exists."""
        assert proposal.proposal_id is not None
        test_filename = generated_test_filename(proposal.proposal_id)
        test_code = generate_patch_test(
            rel_path=proposal.file_path,
            original=original,
            proposed=proposed,
            patch_kind=proposal.patch_kind,
            evidence=evidence,
            proposal_id=proposal.proposal_id,
        )
        comparison = compare_sources(
            rel_path=proposal.file_path,
            original=original,
            proposed=proposed,
            unified_diff=proposal.unified_diff,
            baseline_passed=None,
            candidate_passed=None,
            run_id=None,
        )
        updated = self.storage.update_proposal(
            proposal.proposal_id,
            {
                "test_code": test_code,
                "test_file_path": f"tests/{test_filename}",
                "comparison": comparison,
            },
        )
        prop_dict = (updated or proposal).to_dict()
        prop_dict["test_code"] = test_code
        prop_dict["comparison"] = comparison

        self._record(
            "proposal_created",
            (
                f"{summary_verb} proposal #{proposal.proposal_id} for {proposal.file_path} "
                f"[{proposal.category}/{proposal.patch_kind}] — backup created, diff ready, awaiting explicit approval."
            ),
            actor=actor,
            proposal_id=proposal.proposal_id,
            finding_fingerprint=proposal.finding_fingerprint,
            details={
                "file_path": proposal.file_path,
                "category": proposal.category,
                "patch_kind": proposal.patch_kind,
                "original_sha256": proposal.original_sha256,
                "proposed_sha256": proposal.proposed_sha256,
                "backup_path": proposal.backup_path,
                "backup_sha256": proposal.backup_sha256,
                "generated_test_file": f"tests/{test_filename}",
                "production_modified": False,
            },
        )
        self._emit(
            "dark_evolution.proposal_created",
            {"proposal_id": proposal.proposal_id, "file_path": proposal.file_path, "status": "pending"},
        )
        return {
            "ok": True,
            "proposal": prop_dict,
            "test_code": test_code,
            "next_step": (
                "Review the explanation and unified diff, then explicitly approve. "
                "Approval and isolated tests never modify production files."
            ),
        }

    @_serialized
    def propose_from_finding(
        self,
        scan_id: int,
        fingerprint: str,
        actor: str = "operator",
    ) -> Dict[str, Any]:
        """Generate a proposed patch + backup + tests for a finding. Never modifies the source file."""
        who = (actor or "").strip() or "operator"
        scan = self.storage.get_scan(scan_id)
        if scan is None:
            return {"ok": False, "error": f"Scan #{scan_id} not found. Run a fresh scan first."}
        finding = self.storage.get_finding(scan_id, str(fingerprint or ""))
        if finding is None:
            return {"ok": False, "error": f"Finding '{fingerprint}' not found in scan #{scan_id}."}

        rel = finding["file_path"]
        protected, pattern = self._is_protected(rel)
        if protected:
            reason = (
                f"BLOCKED: finding in protected path '{rel}' (matched '{pattern}') — security, permission, "
                "configuration and credential files can never be auto-modified."
            )
            self._record(
                "proposal_blocked",
                reason,
                actor=who,
                finding_fingerprint=finding["fingerprint"],
                details={"file_path": rel, "code": finding["code"], "matched_pattern": pattern},
            )
            raise ProtectedPathError(reason)

        if not finding.get("auto_patchable") or not finding.get("patch_kind"):
            return {
                "ok": False,
                "error": (
                    f"Finding '{finding['code']}' is advisory only (no automatic patch generator). "
                    "Use a manual proposal or implement it yourself."
                ),
            }

        rel_safe, path, original = self._read_source(rel)
        original_sha = sha256_text(original)

        # Deduplicate an identical, still-active proposal for the same finding & current file content.
        for existing in self.storage.list_proposals(limit=500):
            if (
                existing.finding_fingerprint == finding["fingerprint"]
                and existing.file_path == rel_safe
                and existing.original_sha256 == original_sha
                and existing.status in _DEDUPE_STATUSES
            ):
                return {
                    "ok": True,
                    "deduplicated": True,
                    "proposal": existing.to_dict(),
                    "next_step": "An active proposal for this finding already exists and needs review.",
                }

        generated = generate_auto_patch(original, finding)
        proposed = generated["proposed_content"]
        if len(proposed.encode("utf-8")) > self.config.max_patch_bytes:
            raise ValueError("Proposed content exceeds max_patch_bytes limit.")
        if proposed == original:
            return {"ok": False, "error": "Generated patch did not change the file."}

        diff = unified_diff_for(rel_safe, original, proposed)
        if len(diff.encode("utf-8")) > self.config.max_patch_bytes:
            raise ValueError("Unified diff exceeds max_patch_bytes limit.")

        backup_path = self._create_backup(rel_safe, original)
        backup_sha = sha256_text(_read_exact(backup_path))

        proposal = EvolutionProposal(
            file_path=rel_safe,
            category=finding["category"],
            finding_fingerprint=finding["fingerprint"],
            finding_code=finding["code"],
            patch_kind=generated["patch_kind"],
            original_sha256=original_sha,
            proposed_sha256=sha256_text(proposed),
            unified_diff=diff,
            explanation=generated["explanation"],
            rationale=f"{finding['message']} Suggestion: {finding['suggestion']}"[:500],
            status="pending",
            backup_path=str(backup_path),
            backup_sha256=backup_sha,
            created_by=who,
        )
        stored = self.storage.add_proposal(proposal, original_content=original, proposed_content=proposed)
        evidence = dict(finding.get("evidence") or {})
        result = self._finalize_proposal(stored, original, proposed, evidence, who, "Generated")
        self._log(
            "INFO",
            f"Proposal #{stored.proposal_id} generated for {rel_safe} ({generated['patch_kind']}); production untouched",
        )
        return result

    @_serialized
    def propose_manual_change(
        self,
        rel_path: str,
        new_content: str,
        explanation: str = "",
        rationale: str = "",
        actor: str = "operator",
        category: str = "manual",
    ) -> Dict[str, Any]:
        """Create a manual proposal with backup, diff, validation and generated tests. No source change."""
        who = (actor or "").strip() or "operator"
        if not isinstance(new_content, str):
            raise ValueError("new_content must be a string.")
        rel, _path, original = self._read_source(rel_path)
        if original == new_content:
            return {"ok": False, "error": "Proposed content is identical to the current file."}
        if len(new_content.encode("utf-8")) > self.config.max_file_bytes:
            raise ValueError("Proposed content exceeds max_file_bytes limit.")
        if len(new_content.encode("utf-8")) > self.config.max_patch_bytes:
            raise ValueError("Proposed content exceeds max_patch_bytes limit.")
        if rel.lower().endswith(".py"):
            try:
                import ast

                ast.parse(new_content)
            except SyntaxError as exc:
                raise ValueError(f"Proposed Python content has a syntax error: {exc.msg} (line {exc.lineno}).") from exc
        elif rel.lower().endswith(".json"):
            try:
                json.loads(new_content)
            except (ValueError, TypeError) as exc:
                raise ValueError(f"Proposed JSON content is invalid: {exc}") from exc

        from code_intelligence.analyzers import analyze_content

        validation = analyze_content(new_content, rel)
        if not validation.syntax_ok:
            raise ValueError("Proposed content failed static syntax validation; refusing to create proposal.")

        diff = unified_diff_for(rel, original, new_content)
        if len(diff.encode("utf-8")) > self.config.max_patch_bytes:
            raise ValueError("Unified diff exceeds max_patch_bytes limit.")
        backup_path = self._create_backup(rel, original)
        backup_sha = sha256_text(_read_exact(backup_path))

        proposal = EvolutionProposal(
            file_path=rel,
            category=str(category or "manual")[:30],
            finding_fingerprint="",
            finding_code="MANUAL",
            patch_kind="manual",
            original_sha256=sha256_text(original),
            proposed_sha256=sha256_text(new_content),
            unified_diff=diff,
            explanation=manual_explanation(rel, explanation, rationale),
            rationale=rationale.strip()[:500],
            status="pending",
            backup_path=str(backup_path),
            backup_sha256=backup_sha,
            created_by=who,
        )
        stored = self.storage.add_proposal(proposal, original_content=original, proposed_content=new_content)
        return self._finalize_proposal(stored, original, new_content, {}, who, "Manually created")

    # ------------------------------------------------------------------
    # Explicit approval / rejection
    # ------------------------------------------------------------------

    def get_proposal(self, proposal_id: int, include_content: bool = False) -> Dict[str, Any]:
        prop = self.storage.get_proposal(proposal_id, include_content=include_content)
        if prop is None:
            return {"ok": False, "error": f"Proposal #{proposal_id} not found."}
        data = prop.to_dict()
        data["test_runs"] = self.storage.list_test_runs(proposal_id, limit=10)
        data["reports"] = self.storage.list_reports(proposal_id, limit=50)
        data["deployments"] = self.storage.list_deployments(proposal_id, limit=20)
        data["history"] = self.storage.list_history(proposal_id=proposal_id, limit=100)
        data["backup_exists"] = bool(prop.backup_path) and Path(prop.backup_path).is_file()
        data["backup_verified"] = self._backup_sha(prop.backup_path) == prop.original_sha256
        return {"ok": True, "proposal": data}

    def list_proposals(
        self,
        limit: int = 50,
        status: Optional[str] = None,
        category: Optional[str] = None,
    ) -> Dict[str, Any]:
        items = [p.to_dict() for p in self.storage.list_proposals(limit=limit, status=status or None, category=category or None)]
        return {"ok": True, "items": items}

    @_serialized
    def approve_proposal(self, proposal_id: int, approved_by: str) -> Dict[str, Any]:
        """Explicit human approval gate. Does NOT apply or modify any production file."""
        who = str(approved_by or "").strip()
        if not who:
            raise ValueError("Explicit approved_by user identity is required.")
        prop = self.storage.get_proposal(proposal_id)
        if prop is None:
            return {"ok": False, "error": f"Proposal #{proposal_id} not found."}
        if prop.status != "pending":
            return {
                "ok": False,
                "error": f"Proposal #{proposal_id} is '{prop.status}' and cannot be approved (only 'pending' proposals can).",
            }
        updated = self.storage.update_proposal(
            proposal_id,
            {"status": "approved", "approved_by": who, "approved_at": utc_now_iso()},
        )
        self._record(
            "proposal_approved",
            f"Proposal #{proposal_id} ({prop.file_path}) explicitly approved by {who}. Production file still unchanged; isolated tests are next.",
            actor=who,
            proposal_id=proposal_id,
            finding_fingerprint=prop.finding_fingerprint,
            details={"proposal_id": proposal_id, "file_path": prop.file_path, "production_modified": False},
        )
        self._emit("dark_evolution.proposal_approved", {"proposal_id": proposal_id, "approved_by": who})
        return {"ok": True, "proposal": updated.to_dict() if updated else None}

    @_serialized
    def reject_proposal(self, proposal_id: int, actor: str = "operator", reason: str = "") -> Dict[str, Any]:
        who = (actor or "").strip() or "operator"
        prop = self.storage.get_proposal(proposal_id)
        if prop is None:
            return {"ok": False, "error": f"Proposal #{proposal_id} not found."}
        if prop.status not in ("pending", "approved", "tests_passed", "tests_failed"):
            return {"ok": False, "error": f"Proposal #{proposal_id} is '{prop.status}' and cannot be rejected."}
        updated = self.storage.update_proposal(proposal_id, {"status": "rejected"})
        self._record(
            "proposal_rejected",
            f"Proposal #{proposal_id} ({prop.file_path}) rejected by {who}" + (f": {reason.strip()}" if reason.strip() else ""),
            actor=who,
            proposal_id=proposal_id,
            finding_fingerprint=prop.finding_fingerprint,
            details={"proposal_id": proposal_id, "file_path": prop.file_path, "reason": reason.strip()[:300]},
        )
        self._emit("dark_evolution.proposal_rejected", {"proposal_id": proposal_id, "actor": who})
        return {"ok": True, "proposal": updated.to_dict() if updated else None}

    # ------------------------------------------------------------------
    # Isolated sandbox testing + old/new comparison
    # ------------------------------------------------------------------

    @_serialized
    def run_isolated_tests(self, proposal_id: int, actor: str = "operator") -> Dict[str, Any]:
        """
        Run generated tests in ephemeral baseline/candidate sandbox copies.

        Requires an explicitly approved proposal. The production tree is NEVER written to.
        """
        who = str(actor or "").strip()
        if not who:
            raise ValueError("Explicit user identity is required to run isolated tests.")
        prop = self.storage.get_proposal(proposal_id, include_content=True)
        if prop is None:
            return {"ok": False, "error": f"Proposal #{proposal_id} not found."}
        if prop.status == "pending":
            return {
                "ok": False,
                "error": f"Proposal #{proposal_id} must be explicitly approved before isolated tests can run.",
            }
        if prop.status not in ("approved", "tests_failed", "tests_passed"):
            return {
                "ok": False,
                "error": f"Proposal #{proposal_id} is '{prop.status}'; isolated tests are not applicable.",
            }
        original = getattr(prop, "_original_content", "")
        proposed = getattr(prop, "_proposed_content", "")
        if not original or not proposed:
            return {"ok": False, "error": "Stored proposal content is missing; create a new proposal."}

        test_filename = (
            Path(prop.test_file_path).name if prop.test_file_path else generated_test_filename(proposal_id)
        )
        test_code = prop.test_code
        if not test_code:
            test_code = generate_patch_test(
                rel_path=prop.file_path,
                original=original,
                proposed=proposed,
                patch_kind=prop.patch_kind,
                evidence={},
                proposal_id=proposal_id,
            )
        # Never allow a path-traversal style test filename.
        if "/" in test_filename or "\\" in test_filename or not test_filename.endswith(".py"):
            test_filename = generated_test_filename(proposal_id)

        self._record(
            "tests_started",
            f"Isolated sandbox tests started for proposal #{proposal_id} ({prop.file_path}) by {who}. Production untouched.",
            actor=who,
            proposal_id=proposal_id,
            finding_fingerprint=prop.finding_fingerprint,
            details={"run_by": who, "sandbox_only": True},
            make_report=False,
        )
        result = run_in_sandbox(
            base_dir=self.base_dir,
            config=self.config,
            rel_path=prop.file_path,
            original=original,
            proposed=proposed,
            test_filename=test_filename,
            test_code=test_code,
        )
        run_id = self.storage.add_test_run(
            proposal_id=proposal_id,
            baseline_passed=bool(result["baseline_passed"]),
            candidate_passed=bool(result["candidate_passed"]),
            exit_code=result.get("exit_code"),
            timed_out=bool(result.get("timed_out")),
            duration_ms=int(result.get("duration_ms") or 0),
            output_excerpt=str(result.get("output_excerpt") or ""),
            workspace_path=str(result.get("workspace_path") or ""),
            test_file=f"tests/{test_filename}",
        )
        comparison = compare_sources(
            rel_path=prop.file_path,
            original=original,
            proposed=proposed,
            unified_diff=prop.unified_diff,
            baseline_passed=bool(result["baseline_passed"]),
            candidate_passed=bool(result["candidate_passed"]),
            run_id=run_id,
        )
        passed = bool(result["candidate_passed"])
        new_status = "tests_passed" if passed else "tests_failed"
        updated = self.storage.update_proposal(
            proposal_id,
            {
                "status": new_status,
                "test_passed": passed,
                "baseline_passed": bool(result["baseline_passed"]),
                "last_test_run_id": run_id,
                "comparison": comparison,
            },
        )
        if passed:
            summary = (
                f"Isolated tests PASSED for proposal #{proposal_id} ({prop.file_path}) — run #{run_id}, "
                f"baseline={'PASS' if result['baseline_passed'] else 'FAIL'}, candidate=PASS. "
                "Deployment is now available but still requires explicit user action."
            )
        else:
            summary = (
                f"Isolated tests FAILED for proposal #{proposal_id} ({prop.file_path}) — run #{run_id}. "
                "Deployment is blocked and production was never modified."
            )
        self._record(
            "tests_passed" if passed else "tests_failed",
            summary,
            actor=who,
            proposal_id=proposal_id,
            finding_fingerprint=prop.finding_fingerprint,
            details={
                "run_id": run_id,
                "baseline_passed": bool(result["baseline_passed"]),
                "candidate_passed": passed,
                "exit_code": result.get("exit_code"),
                "duration_ms": result.get("duration_ms"),
                "timed_out": bool(result.get("timed_out")),
                "sandbox_only": True,
                "conclusion": comparison["conclusion"],
            },
        )
        self._emit(
            "dark_evolution.tests_passed" if passed else "dark_evolution.tests_failed",
            {"proposal_id": proposal_id, "run_id": run_id, "passed": passed},
        )
        return {
            "ok": True,
            "passed": passed,
            "message": summary,
            "test_run": self.storage.get_test_run(run_id),
            "comparison": comparison,
            "proposal": updated.to_dict() if updated else None,
        }

    def compare_proposal(self, proposal_id: int, actor: str = "operator", record: bool = True) -> Dict[str, Any]:
        """Compare old and new implementations (static metrics + latest isolated test outcome)."""
        prop = self.storage.get_proposal(proposal_id, include_content=True)
        if prop is None:
            return {"ok": False, "error": f"Proposal #{proposal_id} not found."}
        original = getattr(prop, "_original_content", "")
        proposed = getattr(prop, "_proposed_content", "")
        comparison = compare_sources(
            rel_path=prop.file_path,
            original=original,
            proposed=proposed,
            unified_diff=prop.unified_diff,
            baseline_passed=prop.baseline_passed,
            candidate_passed=prop.test_passed,
            run_id=prop.last_test_run_id,
        )
        updated = self.storage.update_proposal(proposal_id, {"comparison": comparison})
        if record:
            self._record(
                "comparison_generated",
                f"Old/new comparison generated for proposal #{proposal_id} ({prop.file_path}): {comparison['conclusion']}",
                actor=(actor or "").strip() or "operator",
                proposal_id=proposal_id,
                finding_fingerprint=prop.finding_fingerprint,
                details={"comparison": comparison},
                make_report=False,
            )
        return {"ok": True, "comparison": comparison, "proposal": updated.to_dict() if updated else None}

    # ------------------------------------------------------------------
    # Explicit deployment & rollback
    # ------------------------------------------------------------------

    @_serialized
    def deploy_proposal(self, proposal_id: int, deployed_by: str) -> Dict[str, Any]:
        """
        Apply an approved, isolated-test-passed proposal to the real project file.

        This is the ONLY code path (besides rollback) that writes production source files.
        """
        who = str(deployed_by or "").strip()
        if not who:
            raise ValueError("Explicit deployed_by user identity is required.")
        prop = self.storage.get_proposal(proposal_id, include_content=True)
        if prop is None:
            return {"ok": False, "error": f"Proposal #{proposal_id} not found."}
        if prop.status != "tests_passed":
            return {
                "ok": False,
                "error": (
                    f"Proposal #{proposal_id} cannot be deployed: status is '{prop.status}'. "
                    "Required sequence: explicit approval -> passing isolated tests -> explicit deployment."
                ),
            }
        if prop.test_passed is not True:
            return {"ok": False, "error": "Latest isolated test result is not a pass; deployment blocked."}
        runs = self.storage.list_test_runs(proposal_id, limit=1)
        if not runs or runs[0]["run_id"] != prop.last_test_run_id or not runs[0]["candidate_passed"]:
            return {"ok": False, "error": "No verified passing isolated test run matches this proposal; deployment blocked."}
        if not prop.approved_by or not prop.approved_at:
            return {"ok": False, "error": "Proposal has no recorded explicit approval; deployment blocked."}

        # Defense in depth: re-check the protected path guard at deploy time.
        path = self._resolve_safe_path(prop.file_path, allow_protected=False)
        if not path.exists() or not path.is_file():
            return {"ok": False, "error": f"Target file '{prop.file_path}' no longer exists."}
        current = _read_exact(path)
        current_sha = sha256_text(current)
        if current_sha != prop.original_sha256:
            return {
                "ok": False,
                "error": (
                    "File changed since the proposal/backup was created; deployment aborted to prevent overwriting newer edits. "
                    "Run a fresh scan and create a new proposal."
                ),
            }

        # Verify (or safely recreate from the unchanged original) the mandatory backup.
        backup_ok = self._backup_sha(prop.backup_path) == prop.original_sha256
        backup_path = prop.backup_path
        if not backup_ok:
            backup_path = str(self._create_backup(prop.file_path, current))
            backup_sha = sha256_text(current)
            self.storage.update_proposal(proposal_id, {"backup_path": backup_path, "backup_sha256": backup_sha})
            self._record(
                "backup_recreated",
                f"Backup for proposal #{proposal_id} was missing or failed verification; recreated before deployment.",
                actor=who,
                proposal_id=proposal_id,
                details={"backup_path": backup_path, "backup_sha256": backup_sha},
                make_report=False,
            )

        proposed = getattr(prop, "_proposed_content", "")
        if not proposed:
            return {"ok": False, "error": "Stored proposed content is missing; deployment aborted."}
        if sha256_text(proposed) != prop.proposed_sha256:
            return {"ok": False, "error": "Stored proposed content failed its integrity check; deployment aborted."}
        if len(proposed.encode("utf-8")) > self.config.max_patch_bytes:
            return {"ok": False, "error": "Proposed content exceeds max_patch_bytes; deployment aborted."}

        tmp = path.with_name(path.name + ".dark_evolution.tmp")
        try:
            _write_exact(tmp, proposed)
            os.replace(tmp, path)
        except OSError as exc:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            return {"ok": False, "error": f"Failed to write proposed content: {exc}"}

        after = _read_exact(path)
        if sha256_text(after) != prop.proposed_sha256:
            # Extremely defensive: restore original immediately if verification fails.
            try:
                shutil.copy2(backup_path, path)
            except OSError:
                pass
            return {"ok": False, "error": "Post-write verification failed; original file restored from backup."}

        now = utc_now_iso()
        updated = self.storage.update_proposal(
            proposal_id,
            {"status": "deployed", "deployed_by": who, "deployed_at": now},
        )
        deployment_id = self.storage.add_deployment(
            proposal_id=proposal_id,
            action="deploy",
            actor=who,
            file_path=prop.file_path,
            backup_path=backup_path,
            before_sha256=prop.original_sha256,
            after_sha256=prop.proposed_sha256,
            note=f"Explicit user-controlled deployment after isolated tests (run #{prop.last_test_run_id}).",
        )
        self._record(
            "proposal_deployed",
            f"Proposal #{proposal_id} deployed to {prop.file_path} by {who} after approval by {prop.approved_by} and passing isolated tests.",
            actor=who,
            proposal_id=proposal_id,
            finding_fingerprint=prop.finding_fingerprint,
            details={
                "deployment_id": deployment_id,
                "file_path": prop.file_path,
                "before_sha256": prop.original_sha256,
                "after_sha256": prop.proposed_sha256,
                "backup_path": backup_path,
                "approved_by": prop.approved_by,
                "test_run_id": prop.last_test_run_id,
            },
        )
        self._emit(
            "dark_evolution.proposal_deployed",
            {"proposal_id": proposal_id, "file_path": prop.file_path, "deployed_by": who},
        )
        self._log("INFO", f"Proposal #{proposal_id} deployed to {prop.file_path} by {who}")
        return {
            "ok": True,
            "proposal": updated.to_dict() if updated else None,
            "deployment": {"deployment_id": deployment_id, "backup_path": backup_path, "deployed_at": now},
            "rollback_available": True,
        }

    @_serialized
    def rollback_proposal(self, proposal_id: int, actor: str = "operator") -> Dict[str, Any]:
        """Restore the exact original content from the pre-deployment backup."""
        who = (actor or "").strip() or "operator"
        prop = self.storage.get_proposal(proposal_id, include_content=True)
        if prop is None:
            return {"ok": False, "error": f"Proposal #{proposal_id} not found."}
        if prop.status == "rolled_back":
            return {"ok": False, "error": f"Proposal #{proposal_id} has already been rolled back."}
        if prop.status != "deployed":
            return {
                "ok": False,
                "error": f"Proposal #{proposal_id} is '{prop.status}' and not deployed; nothing to roll back.",
            }

        path = self._resolve_safe_path(prop.file_path, allow_protected=False)
        current = _read_exact(path) if path.exists() else ""
        if sha256_text(current) != prop.proposed_sha256:
            return {
                "ok": False,
                "error": (
                    "File changed after deployment; rollback aborted to avoid overwriting newer edits. "
                    "Reconcile the file manually before retrying."
                ),
            }

        original = getattr(prop, "_original_content", "")
        backup_sha = self._backup_sha(prop.backup_path)
        backup_path = Path(prop.backup_path) if prop.backup_path else None
        source_kind = "backup"
        if backup_path is not None and backup_path.is_file():
            if backup_sha != prop.original_sha256:
                return {
                    "ok": False,
                    "error": "Backup file integrity check failed (checksum mismatch); rollback aborted for safety.",
                }
            original = _read_exact(backup_path)
        else:
            if not original or sha256_text(original) != prop.original_sha256:
                return {
                    "ok": False,
                    "error": "Backup file is missing and no verified original snapshot is available; rollback aborted.",
                }
            source_kind = "stored_original_snapshot"

        if sha256_text(original) != prop.original_sha256:
            return {"ok": False, "error": "Original content failed checksum verification; rollback aborted."}

        tmp = path.with_name(path.name + ".dark_evolution_rollback.tmp")
        try:
            _write_exact(tmp, original)
            os.replace(tmp, path)
        except OSError as exc:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            return {"ok": False, "error": f"Failed to restore original content: {exc}"}

        restored = _read_exact(path)
        if sha256_text(restored) != prop.original_sha256:
            return {"ok": False, "error": "Post-rollback verification failed: restored file checksum mismatch."}

        now = utc_now_iso()
        updated = self.storage.update_proposal(
            proposal_id,
            {"status": "rolled_back", "rolled_back_by": who, "rolled_back_at": now},
        )
        deployment_id = self.storage.add_deployment(
            proposal_id=proposal_id,
            action="rollback",
            actor=who,
            file_path=prop.file_path,
            backup_path=prop.backup_path,
            before_sha256=prop.proposed_sha256,
            after_sha256=prop.original_sha256,
            note=f"Rollback restored exact pre-deployment content ({source_kind}).",
        )
        self._record(
            "proposal_rolled_back",
            f"Proposal #{proposal_id} rolled back on {prop.file_path} by {who}; exact original bytes restored from {source_kind}.",
            actor=who,
            proposal_id=proposal_id,
            finding_fingerprint=prop.finding_fingerprint,
            details={
                "deployment_id": deployment_id,
                "file_path": prop.file_path,
                "restored_sha256": prop.original_sha256,
                "source": source_kind,
                "backup_path": prop.backup_path,
            },
        )
        self._emit(
            "dark_evolution.proposal_rolled_back",
            {"proposal_id": proposal_id, "file_path": prop.file_path, "actor": who},
        )
        self._log("INFO", f"Proposal #{proposal_id} rolled back on {prop.file_path} by {who}")
        return {
            "ok": True,
            "proposal": updated.to_dict() if updated else None,
            "restored_sha256": prop.original_sha256,
            "rollback_source": source_kind,
        }

    # ------------------------------------------------------------------
    # Reports, comparison feed, snapshots & history
    # ------------------------------------------------------------------

    def get_change_report(self, proposal_id: int) -> Dict[str, Any]:
        """Assemble the full change report for a proposal, including gates and history."""
        prop = self.storage.get_proposal(proposal_id, include_content=False)
        if prop is None:
            return {"ok": False, "error": f"Proposal #{proposal_id} not found."}
        backup_present = bool(prop.backup_path) and Path(prop.backup_path).is_file()
        backup_verified = self._backup_sha(prop.backup_path) == prop.original_sha256
        runs = self.storage.list_test_runs(proposal_id, limit=20)
        gates = {
            "backup_required": True,
            "backup_present": backup_present,
            "backup_verified": backup_verified,
            "explanation_present": bool(prop.explanation.strip()),
            "diff_present": bool(prop.unified_diff.strip()),
            "explicit_approval": bool(prop.approved_by and prop.approved_at),
            "isolated_tests_passed": prop.test_passed is True,
            "comparison_generated": bool(prop.comparison),
            "deployment_ready": prop.status == "tests_passed" and prop.test_passed is True,
            "deployed": prop.status == "deployed",
            "rollback_available": prop.status == "deployed" and backup_present,
        }
        report = {
            "generated_at": utc_now_iso(),
            "proposal": prop.to_dict(),
            "gates": gates,
            "comparison": prop.comparison,
            "test_runs": runs,
            "deployments": self.storage.list_deployments(proposal_id, limit=20),
            "reports": self.storage.list_reports(proposal_id, limit=100),
            "history": self.storage.list_history(proposal_id=proposal_id, limit=200),
            "backup": {"path": prop.backup_path, "sha256": prop.backup_sha256, "verified": backup_verified},
        }
        return {"ok": True, "report": report}

    def list_reports(self, limit: int = 100, proposal_id: Optional[int] = None) -> Dict[str, Any]:
        return {"ok": True, "items": self.storage.list_reports(proposal_id=proposal_id, limit=limit)}

    def history(
        self,
        limit: int = 200,
        event_type: Optional[str] = None,
        proposal_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        items = self.storage.list_history(limit=limit, event_type=event_type or None, proposal_id=proposal_id)
        return {"ok": True, "items": items, "total": self.storage.stats()["history_entries"]}

    def list_deployments(self, limit: int = 50) -> Dict[str, Any]:
        return {"ok": True, "items": self.storage.list_deployments(limit=limit)}

    def list_snapshots(self, limit: int = 20) -> Dict[str, Any]:
        return {"ok": True, "items": self.storage.list_snapshots(limit=limit)}

    @_serialized
    def record_snapshot(self, actor: str = "operator") -> Dict[str, Any]:
        """Persist a snapshot of the latest scan/stats for the development timeline."""
        who = (actor or "").strip() or "operator"
        latest = self.storage.latest_scan()
        stats = self.storage.stats()
        summary = {
            "phase": "10",
            "stats": stats,
            "latest_scan": (
                {"scan_id": latest["scan_id"], "summary": latest["summary"], "created_at": latest["created_at"]}
                if latest is not None
                else None
            ),
            "measured_at": utc_now_iso(),
            "actor": who,
            "production_auto_modification": False,
        }
        snapshot_id = self.storage.add_snapshot(latest["scan_id"] if latest is not None else None, summary, actor=who)
        self._record(
            "snapshot_recorded",
            f"Evolution snapshot #{snapshot_id} recorded by {who} (scan #{latest['scan_id'] if latest else 'none'}).",
            actor=who,
            details={"snapshot_id": snapshot_id, "latest_scan_id": latest["scan_id"] if latest else None},
            make_report=False,
        )
        self._emit("dark_evolution.snapshot", {"snapshot_id": snapshot_id, "errors": 0})
        return {"ok": True, "snapshot_id": snapshot_id, "summary": summary}

    def evolution_report(self) -> Dict[str, Any]:
        """Full Phase 10 Dark Evolution report feed (used by /api/evolution/report and dashboards)."""
        latest = self.storage.latest_scan()
        stats = self.storage.stats()
        return {
            "ok": True,
            "phase": "10",
            "mode": "controlled_self_improvement_proposals",
            "production_auto_modification": False,
            "stats": stats,
            "latest_scan": (
                {"scan_id": latest["scan_id"], "summary": latest["summary"], "created_at": latest["created_at"]}
                if latest is not None
                else None
            ),
            "proposals": [p.to_dict() for p in self.storage.list_proposals(limit=50)],
            "reports": self.storage.list_reports(limit=30),
            "history": self.storage.list_history(limit=60),
            "deployments": self.storage.list_deployments(limit=30),
            "test_runs": self.storage.list_test_runs(limit=20),
            "snapshots": self.storage.list_snapshots(limit=12),
            "rules": {
                "explicit_approval_required": True,
                "passing_isolated_tests_required": True,
                "explicit_deployment_required": True,
                "never_auto_modify_security_permissions_credentials": True,
                "protected_patterns": list(MANDATORY_PROTECTED_PATTERNS) + list(self.config.protected_paths),
            },
        }
