"""
DARCK NEURAL CORE — Code Intelligence Service (Phase 08)
Safe project analysis, dependency inspection, documentation generation, test recommendations,
backup-first approval-gated file changes with rollback, restricted command execution,
and DARK EVOLUTION integration.
"""

from __future__ import annotations

import ast
import difflib
import os
import re
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from core.event_bus import EventBus
from core.logging_system import StructuredLogger

from .analyzers import analyze_content, detect_language, sha256_text
from .models import (
    ChangeProposal,
    ChangeReport,
    CodeIntelligenceConfig,
    EXTENSION_TO_LANGUAGE,
    SUPPORTED_LANGUAGES,
    load_code_config,
    utc_now_iso,
)
from .storage import CodeIntelligenceStorage

_STDLIB_MODULES: Set[str] = set(getattr(sys, "stdlib_module_names", ()))
_ALLOWED_EXEC_SUBCOMMANDS = frozenset({"unittest", "py_compile"})


class CodeIntelligenceService:
    """Read-only-by-default programming analysis & change-governance service."""

    def __init__(
        self,
        config: Optional[CodeIntelligenceConfig] = None,
        storage: Optional[CodeIntelligenceStorage] = None,
        event_bus: Optional[EventBus] = None,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.config = config or load_code_config()
        self.config.validate()
        self.base_dir = Path(self.config.base_dir).resolve()
        self.storage = storage if storage is not None else CodeIntelligenceStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.event_bus = event_bus
        self.logger = logger

    def close(self) -> None:
        if self._owns_storage:
            self.storage.close()

    def _log(self, level: str, message: str, error: Optional[BaseException] = None, **ctx: Any) -> None:
        if self.logger is not None:
            self.logger.log(level, "code_intelligence", message, context=ctx, error=error)

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        if self.event_bus is not None:
            self.event_bus.publish(topic, payload, source="code_intelligence")

    # ---------------- Safe Path Resolution ----------------

    def _resolve_safe_path(self, rel_path: str) -> Path:
        raw = str(rel_path or "").strip()
        if not raw:
            raise ValueError("File path is required.")
        candidate = (self.base_dir / raw).resolve()
        try:
            candidate.relative_to(self.base_dir)
        except ValueError as exc:
            raise ValueError(f"Path '{rel_path}' escapes the project root and is blocked.") from exc
        for part in candidate.relative_to(self.base_dir).parts:
            if part in self.config.ignored_dirs:
                raise ValueError(f"Path '{rel_path}' is inside ignored directory '{part}'.")
        return candidate

    def _rel(self, path: Path) -> str:
        return path.resolve().relative_to(self.base_dir).as_posix()

    def _iter_project_files(self) -> List[Path]:
        files: List[Path] = []
        ext_set = set(self.config.supported_extensions)
        ignored = set(self.config.ignored_dirs)
        for root, dirs, filenames in os.walk(self.base_dir):
            dirs[:] = sorted(d for d in dirs if d not in ignored)
            for fname in sorted(filenames):
                p = Path(root) / fname
                if p.suffix.lower() in ext_set:
                    files.append(p)
                    if len(files) >= self.config.max_scan_files:
                        return files
        return files

    # ---------------- Project Structure & Reading ----------------

    def scan_project(self) -> Dict[str, Any]:
        """Analyze project structure without executing or modifying any code."""
        files = self._iter_project_files()
        by_lang: Dict[str, int] = {lang: 0 for lang in SUPPORTED_LANGUAGES}
        loc_by_lang: Dict[str, int] = {lang: 0 for lang in SUPPORTED_LANGUAGES}
        items: List[Dict[str, Any]] = []
        total_bytes = 0
        total_lines = 0
        top_dirs: Set[str] = set()

        for p in files:
            rel = self._rel(p)
            if "/" in rel:
                top_dirs.add(rel.split("/", 1)[0])
            lang = EXTENSION_TO_LANGUAGE.get(p.suffix.lower(), "other")
            size = p.stat().st_size
            total_bytes += size
            lines = 0
            if size <= self.config.max_file_bytes:
                try:
                    lines = len(p.read_text(encoding="utf-8", errors="replace").splitlines())
                except OSError:
                    lines = 0
            total_lines += lines
            if lang in by_lang:
                by_lang[lang] += 1
                loc_by_lang[lang] += lines
            items.append({"path": rel, "language": lang, "lines": lines, "size_bytes": size})

        items_sorted = sorted(items, key=lambda x: x["path"])
        largest = sorted(items, key=lambda x: x["lines"], reverse=True)[:10]
        return {
            "ok": True,
            "project_root": str(self.base_dir),
            "file_count": len(items_sorted),
            "total_lines": total_lines,
            "total_bytes": total_bytes,
            "top_directories": sorted(top_dirs),
            "by_language": by_lang,
            "lines_by_language": loc_by_lang,
            "largest_files": largest,
            "files": items_sorted,
            "code_execution": "disabled_unless_explicitly_approved",
        }

    def read_source(self, rel_path: str) -> Dict[str, Any]:
        """Safely read a supported source file within the project root."""
        path = self._resolve_safe_path(rel_path)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"Source file '{rel_path}' not found.")
        lang = detect_language(path.name)
        size = path.stat().st_size
        if size > self.config.max_file_bytes:
            raise ValueError(f"File '{rel_path}' exceeds max_file_bytes ({size} > {self.config.max_file_bytes}).")
        content = path.read_text(encoding="utf-8", errors="replace")
        return {
            "ok": True,
            "file_path": self._rel(path),
            "language": lang,
            "size_bytes": size,
            "line_count": len(content.splitlines()),
            "sha256": sha256_text(content),
            "content": content,
        }

    # ---------------- Analysis, Docs & Test Recommendations ----------------

    def analyze_file(self, rel_path: str) -> Dict[str, Any]:
        src = self.read_source(rel_path)
        analysis = analyze_content(src["content"], src["file_path"], language=src["language"])
        return {"ok": True, "analysis": analysis.to_dict()}

    def analyze_snippet(self, content: str, language: str = "python", filename: str = "snippet.py") -> Dict[str, Any]:
        if len(content.encode("utf-8")) > self.config.max_file_bytes:
            raise ValueError("Snippet exceeds max_file_bytes limit.")
        analysis = analyze_content(content, filename, language=language)
        return {"ok": True, "analysis": analysis.to_dict()}

    def generate_documentation(self, rel_path: str) -> Dict[str, Any]:
        src = self.read_source(rel_path)
        analysis = analyze_content(src["content"], src["file_path"], language=src["language"])
        return {"ok": True, "file_path": src["file_path"], "markdown": analysis.documentation_md}

    def recommend_tests(self, rel_path: str) -> Dict[str, Any]:
        src = self.read_source(rel_path)
        analysis = analyze_content(src["content"], src["file_path"], language=src["language"])
        return {
            "ok": True,
            "file_path": src["file_path"],
            "language": src["language"],
            "recommendations": analysis.test_recommendations,
            "syntax_ok": analysis.syntax_ok,
        }

    def inspect_dependencies(self) -> Dict[str, Any]:
        """Inspect Python imports across the project and cross-check against requirements.txt."""
        req_file = self.base_dir / "requirements.txt"
        declared: List[str] = []
        if req_file.exists():
            for line in req_file.read_text(encoding="utf-8", errors="replace").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                pkg = re.split(r"[<>=!~;\[]", stripped, maxsplit=1)[0].strip()
                if pkg:
                    declared.append(pkg)

        local_top_names = {
            p.stem for p in self.base_dir.iterdir() if p.is_file() and p.suffix == ".py"
        } | {
            p.name for p in self.base_dir.iterdir() if p.is_dir() and p.name not in self.config.ignored_dirs
        }
        stdlib_used: Set[str] = set()
        external_used: Dict[str, Set[str]] = {}
        local_used: Set[str] = set()
        syntax_errors: List[Dict[str, Any]] = []

        for p in self._iter_project_files():
            if p.suffix.lower() != ".py":
                continue
            rel = self._rel(p)
            try:
                content = p.read_text(encoding="utf-8", errors="replace")
                tree = ast.parse(content, filename=rel)
            except SyntaxError as exc:
                syntax_errors.append({"file": rel, "line": exc.lineno, "error": exc.msg})
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        if top in _STDLIB_MODULES:
                            stdlib_used.add(top)
                        elif top in local_top_names:
                            local_used.add(top)
                        else:
                            external_used.setdefault(top, set()).add(rel)
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        continue
                    top = (node.module or "").split(".")[0]
                    if not top or top == "__future__":
                        continue
                    if top in _STDLIB_MODULES:
                        stdlib_used.add(top)
                    elif top in local_top_names:
                        local_used.add(top)
                    else:
                        external_used.setdefault(top, set()).add(rel)

        return {
            "ok": True,
            "declared_requirements": sorted(declared),
            "stdlib_modules": sorted(stdlib_used),
            "local_packages": sorted(local_used),
            "external_imports": {k: sorted(v) for k, v in sorted(external_used.items())},
            "syntax_errors": syntax_errors,
        }

    # ---------------- Safe Change Workflow (Backup → Diff → Approve → Apply → Test → Rollback) ----------------

    def _create_backup(self, path: Path) -> Path:
        backup_dir = self.config.resolved_backup_dir()
        backup_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        safe_rel = self._rel(path).replace("/", "__")
        target = backup_dir / f"{safe_rel}.{ts}.bak"
        shutil.copy2(path, target)
        return target

    def propose_change(
        self,
        rel_path: str,
        new_content: str,
        rationale: str = "",
        actor: str = "operator",
    ) -> Dict[str, Any]:
        """Step 1 & 2: Create backup and compute proposed unified diff WITHOUT modifying the file."""
        path = self._resolve_safe_path(rel_path)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"Source file '{rel_path}' not found.")
        detect_language(path.name)
        if len(new_content.encode("utf-8")) > self.config.max_file_bytes:
            raise ValueError("Proposed content exceeds max_file_bytes limit.")

        original = path.read_text(encoding="utf-8", errors="replace")
        if original == new_content:
            return {"ok": False, "error": "Proposed content is identical to current file."}

        backup_path = self._create_backup(path)
        rel = self._rel(path)
        diff = "".join(
            difflib.unified_diff(
                original.splitlines(keepends=True),
                new_content.splitlines(keepends=True),
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
            )
        )
        # Validate proposed content statically (never executes code!)
        proposed_analysis = analyze_content(new_content, rel)

        proposal = self.storage.add_proposal(
            ChangeProposal(
                file_path=rel,
                original_sha256=sha256_text(original),
                proposed_sha256=sha256_text(new_content),
                unified_diff=diff,
                rationale=rationale.strip()[:500],
                status="pending",
                backup_path=str(backup_path),
            ),
            original_content=original,
            proposed_content=new_content,
        )
        self.storage.add_report(
            ChangeReport(
                proposal_id=proposal.proposal_id,
                event_type="proposal_created",
                summary=f"Created backup & change proposal #{proposal.proposal_id} for {rel}",
                details={"backup_path": str(backup_path), "syntax_ok": proposed_analysis.syntax_ok},
                actor=actor,
            )
        )
        self._emit("code_intel.proposal_created", {"proposal_id": proposal.proposal_id, "file_path": rel})
        return {
            "ok": True,
            "proposal": proposal.to_dict(),
            "proposed_analysis": proposed_analysis.to_dict(),
            "next_step": "Review the diff and explicitly approve before applying.",
        }

    def approve_change(self, proposal_id: int, approved_by: str) -> Dict[str, Any]:
        """Step 3: Explicit user approval required before a proposal can be applied."""
        who = str(approved_by or "").strip()
        if not who:
            raise ValueError("Explicit approved_by user identity is required.")
        prop = self.storage.get_proposal(proposal_id)
        if prop is None:
            return {"ok": False, "error": f"Proposal #{proposal_id} not found."}
        if prop.status != "pending":
            return {"ok": False, "error": f"Proposal #{proposal_id} is '{prop.status}' and cannot be approved."}
        updated = self.storage.update_proposal(
            proposal_id, {"status": "approved", "approved_by": who, "approved_at": utc_now_iso()}
        )
        self.storage.add_report(
            ChangeReport(
                proposal_id=proposal_id,
                event_type="proposal_approved",
                summary=f"Proposal #{proposal_id} approved by {who}",
                actor=who,
            )
        )
        return {"ok": True, "proposal": updated.to_dict() if updated else None}

    def reject_change(self, proposal_id: int, actor: str = "operator", reason: str = "") -> Dict[str, Any]:
        prop = self.storage.get_proposal(proposal_id)
        if prop is None:
            return {"ok": False, "error": f"Proposal #{proposal_id} not found."}
        if prop.status not in ("pending", "approved"):
            return {"ok": False, "error": f"Proposal #{proposal_id} is '{prop.status}'."}
        updated = self.storage.update_proposal(proposal_id, {"status": "rejected"})
        self.storage.add_report(
            ChangeReport(
                proposal_id=proposal_id,
                event_type="proposal_rejected",
                summary=f"Proposal #{proposal_id} rejected by {actor}" + (f": {reason}" if reason else ""),
                actor=actor,
            )
        )
        return {"ok": True, "proposal": updated.to_dict() if updated else None}

    def apply_change(
        self,
        proposal_id: int,
        run_tests: bool = False,
        test_args: Optional[List[str]] = None,
        approved_by: str = "",
    ) -> Dict[str, Any]:
        """Step 4 & 5: Apply ONLY approved proposal; optionally run restricted tests."""
        prop = self.storage.get_proposal(proposal_id, include_content=True)
        if prop is None:
            return {"ok": False, "error": f"Proposal #{proposal_id} not found."}
        if prop.status != "approved":
            return {"ok": False, "error": f"Proposal #{proposal_id} must be approved first (current: '{prop.status}')."}

        path = self._resolve_safe_path(prop.file_path)
        if not path.exists():
            return {"ok": False, "error": f"Target file '{prop.file_path}' no longer exists."}
        current_hash = sha256_text(path.read_text(encoding="utf-8", errors="replace"))
        if current_hash != prop.original_sha256:
            return {"ok": False, "error": "File changed since backup/proposal was created; aborting to prevent overwrite."}

        # Refresh atomic write
        proposed_content = prop._proposed_content  # type: ignore[attr-defined]
        tmp = path.with_suffix(path.suffix + ".ci_tmp")
        tmp.write_text(proposed_content, encoding="utf-8")
        os.replace(tmp, path)

        updates: Dict[str, Any] = {"status": "applied"}
        test_result: Optional[Dict[str, Any]] = None
        if run_tests:
            exec_actor = str(approved_by or prop.approved_by).strip()
            cmd = test_args if test_args else ["unittest", "discover", "-s", "tests"]
            test_result = self.run_restricted_command(cmd, approved_by=exec_actor)
            passed = bool(test_result.get("ok") and test_result.get("exit_code") == 0)
            updates["test_command"] = " ".join(test_result.get("command") or cmd)
            updates["test_passed"] = passed
            updates["test_output"] = str(test_result.get("output_excerpt") or "")[:4000]
            updates["rollback_recommended"] = not passed

        updated = self.storage.update_proposal(proposal_id, updates)
        self.storage.add_report(
            ChangeReport(
                proposal_id=proposal_id,
                event_type="proposal_applied",
                summary=f"Applied proposal #{proposal_id} to {prop.file_path}"
                + ("" if not run_tests else (" (tests PASSED)" if updates.get("test_passed") else " (tests FAILED — rollback offered)")),
                details={"test_passed": updates.get("test_passed"), "rollback_recommended": updates.get("rollback_recommended", False)},
                actor=approved_by or prop.approved_by,
            )
        )
        self._emit("code_intel.proposal_applied", {"proposal_id": proposal_id, "file_path": prop.file_path})
        return {
            "ok": True,
            "proposal": updated.to_dict() if updated else None,
            "test_result": test_result,
            "rollback_offered": bool(updates.get("rollback_recommended", False)),
        }

    def rollback_change(self, proposal_id: int, actor: str = "operator") -> Dict[str, Any]:
        """Step 6: Restore exact original file content from backup."""
        prop = self.storage.get_proposal(proposal_id, include_content=True)
        if prop is None:
            return {"ok": False, "error": f"Proposal #{proposal_id} not found."}
        if prop.status not in ("applied", "rolled_back"):
            return {"ok": False, "error": f"Proposal #{proposal_id} has not been applied."}

        path = self._resolve_safe_path(prop.file_path)
        backup = Path(prop.backup_path) if prop.backup_path else None
        if backup is not None and backup.exists():
            shutil.copy2(backup, path)
        else:
            path.write_text(prop._original_content, encoding="utf-8")  # type: ignore[attr-defined]

        updated = self.storage.update_proposal(proposal_id, {"status": "rolled_back", "rollback_recommended": False})
        self.storage.add_report(
            ChangeReport(
                proposal_id=proposal_id,
                event_type="proposal_rolled_back",
                summary=f"Rolled back proposal #{proposal_id} on {prop.file_path} from backup",
                actor=actor,
            )
        )
        self._emit("code_intel.proposal_rolled_back", {"proposal_id": proposal_id, "file_path": prop.file_path})
        return {"ok": True, "proposal": updated.to_dict() if updated else None}

    # ---------------- Restricted Execution (Explicit Approval Required) ----------------

    def run_restricted_command(
        self,
        args: List[str],
        approved_by: str,
        timeout_s: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Execute ONLY allowlisted validation/test commands (`python -m unittest|py_compile ...`)
        with shell=False, minimal environment, timeout cap, and explicit user approval.
        """
        who = str(approved_by or "").strip()
        if not who:
            raise ValueError("Explicit approved_by user identity is required to execute commands.")
        if not args or not isinstance(args, list):
            raise ValueError("Command arguments list is required.")
        sub = str(args[0]).strip()
        if sub not in _ALLOWED_EXEC_SUBCOMMANDS:
            raise ValueError(
                f"Command '{sub}' is not permitted in the restricted environment. "
                f"Allowed: {', '.join(sorted(_ALLOWED_EXEC_SUBCOMMANDS))}."
            )
        clean_args = [str(a) for a in args]
        if any("\x00" in a for a in clean_args):
            raise ValueError("Invalid null byte in command arguments.")

        cmd = [sys.executable, "-m", *clean_args]
        cap = min(float(timeout_s or self.config.execution_timeout_s), self.config.execution_timeout_s)
        safe_env = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        timed_out = False
        exit_code: Optional[int] = None
        output = ""
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(self.base_dir),
                env=safe_env,
                shell=False,
                capture_output=True,
                text=True,
                timeout=cap,
                check=False,
            )
            exit_code = proc.returncode
            output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[:4000]
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            output = f"Command timed out after {cap:.1f}s. {(exc.stdout or '')}"[:4000]
        except OSError as exc:
            output = f"Execution error: {exc}"

        exec_id = self.storage.add_execution_audit(cmd, who, exit_code, timed_out, output)
        return {
            "ok": not timed_out and exit_code is not None,
            "exec_id": exec_id,
            "command": cmd,
            "approved_by": who,
            "exit_code": exit_code,
            "timed_out": timed_out,
            "output_excerpt": output,
        }

    # ---------------- DARK EVOLUTION Integration ----------------

    def record_evolution_snapshot(self, actor: str = "code_intelligence") -> Dict[str, Any]:
        """Measure real project health, syntax/static issues & change history for DARK EVOLUTION."""
        scan = self.scan_project()
        issues_by_sev = {"error": 0, "warning": 0, "info": 0}
        syntax_failures: List[str] = []
        for f in scan["files"]:
            try:
                res = self.analyze_file(f["path"])["analysis"]
                for k in issues_by_sev:
                    issues_by_sev[k] += res["issue_counts"][k]
                if not res["syntax_ok"]:
                    syntax_failures.append(f["path"])
            except Exception as exc:
                self._log("WARNING", f"Skipped file during evolution snapshot: {f['path']}", error=exc)
        st = self.storage.stats()
        summary = {
            "file_count": scan["file_count"],
            "total_lines": scan["total_lines"],
            "by_language": scan["by_language"],
            "issues_by_severity": issues_by_sev,
            "syntax_failures": syntax_failures,
            "proposals": st,
            "measured_at": utc_now_iso(),
            "actor": actor,
        }
        snap_id = self.storage.add_evolution_snapshot(summary)
        self._emit("dark_evolution.snapshot", {"snapshot_id": snap_id, "errors": issues_by_sev["error"]})
        return {"ok": True, "snapshot_id": snap_id, "summary": summary}

    def evolution_report(self) -> Dict[str, Any]:
        """Return real DARK EVOLUTION integration feed: snapshots, reports & change stats."""
        return {
            "ok": True,
            "stats": self.storage.stats(),
            "snapshots": self.storage.list_evolution_snapshots(limit=12),
            "recent_reports": [r.to_dict() for r in self.storage.list_reports(limit=20)],
            "proposals": [p.to_dict() for p in self.storage.list_proposals(limit=20)],
            "executions": self.storage.list_executions(limit=10),
        }

    def status(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "phase": "08",
            "supported_languages": list(SUPPORTED_LANGUAGES),
            "auto_execution": False,
            "restricted_commands": sorted(_ALLOWED_EXEC_SUBCOMMANDS),
            "require_explicit_approval": self.config.require_explicit_approval,
            "backup_dir": str(self.config.resolved_backup_dir()),
            "stats": self.storage.stats(),
        }
