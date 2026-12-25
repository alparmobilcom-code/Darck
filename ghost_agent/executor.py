"""
DARCK NEURAL CORE — Ghost Agent Step Executor (Phase 13)

Executes planned, dependency-ordered steps with path confinement, backup-first
writes, reversible deletions, allowlisted commands, and explicit refusal for
system changes or downloaded-code execution. All file mutations are recorded in
the Ghost Agent audit store and backed up before they happen.
"""

from __future__ import annotations

import difflib
import hashlib
import shutil
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import (
    Approval,
    ExecutionRecord,
    FileChange,
    utc_now_iso,
)
from .safety import GhostSafety, SafetyError


class StepExecutionError(Exception):
    def __init__(self, message: str, *, retryable: bool = False, output: str = "") -> None:
        super().__init__(message)
        self.retryable = retryable
        self.output = output


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 20)] + "\n...[truncated]"


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _unified_diff(original: str, proposed: str, rel: str) -> str:
    return "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            proposed.splitlines(keepends=True),
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
        )
    )


class GhostExecutor:
    def __init__(
        self,
        config: Any,
        safety: GhostSafety,
        storage: Any,
        code_intelligence: Any = None,
        web_hunter: Any = None,
        deep_reader: Any = None,
        logger: Any = None,
        event_bus: Any = None,
    ) -> None:
        self.config = config
        self.safety = safety
        self.storage = storage
        self.code_intelligence = code_intelligence
        self.web_hunter = web_hunter
        self.deep_reader = deep_reader
        self.logger = logger
        self.event_bus = event_bus

    # ------------------------------------------------------------------ dispatch

    def execute_step(
        self,
        workflow: Dict[str, Any],
        step: Dict[str, Any],
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, Any]:
        workflow_id = workflow["workflow_id"]
        action = step["action"]
        params = dict(step.get("params") or {})
        if cancel_event is not None and cancel_event.is_set():
            raise StepExecutionError("Workflow cancellation requested before step execution.", retryable=False)

        if action == "analyze_request":
            return self._step_analyze_request(workflow, step)
        if action == "read_files":
            return self._step_read_files(workflow, step, params)
        if action == "analyze_files":
            return self._step_analyze_files(workflow, step, params)
        if action == "list_files":
            return self._step_list_files(workflow, step, params)
        if action == "process_document":
            return self._step_process_document(workflow, step, params)
        if action == "web_research":
            return self._step_web_research(workflow, step, params)
        if action == "propose_changes":
            return self._step_propose_changes(workflow, step, params)
        if action == "apply_changes":
            return self._step_apply_changes(workflow, step, params)
        if action == "run_command":
            return self._step_run_command(workflow, step, params)
        if action == "synthesize":
            return self._step_synthesize(workflow, step)
        if action == "report":
            return self._step_report(workflow, step)
        raise StepExecutionError(f"Unknown action '{action}'.", retryable=False)

    def ensure_step_approval(
        self,
        workflow_id: str,
        step: Dict[str, Any],
        actor: str = "user",
    ) -> Optional[Dict[str, Any]]:
        """Return an approved approval, or the pending/blocked decision that gates the step."""

        if not step.get("requires_approval"):
            return None
        approval_id = step.get("approval_id")
        if approval_id:
            approval = self.storage.get_approval(approval_id)
            if approval is not None:
                return approval
        for existing in self.storage.list_approvals(workflow_id=workflow_id, limit=200):
            if existing.get("step_id") == step["step_id"] and existing.get("status") in ("pending", "approved"):
                return existing
        approval = self._create_approval(workflow_id, step, actor)
        self.storage.update_step(workflow_id, step["step_id"], approval_id=approval["approval_id"])
        return approval

    def _create_approval(
        self,
        workflow_id: str,
        step: Dict[str, Any],
        actor: str,
    ) -> Dict[str, Any]:
        action = str(step.get("action") or "")
        params = dict(step.get("params") or {})
        if action == "run_command":
            target = " ".join(str(part) for part in (params.get("command") or []))
            rationale = (
                "Execute an allowlisted, restricted verification command. "
                "The command runs with shell=False, a minimal environment, a timeout, "
                "and an explicit operator decision. Downloaded code is never executed."
            )
        elif action == "apply_changes":
            propose = self.storage.get_step(workflow_id, str(params.get("approval_from_step") or "propose_changes")) or {}
            propose_result = propose.get("result") or {}
            change_ids = propose_result.get("change_ids") or []
            target = f"file changes batch ({len(change_ids)} change(s))"
            rationale = (
                "Apply pre-prepared file changes. Backups/trash journals exist and the "
                "batch can be rolled back. Re-checks original hashes before writing."
            )
        else:
            target = str(step.get("title") or action)
            rationale = str(step.get("description") or "Sensitive agent action requires explicit approval.")
        approval = Approval(
            approval_id=f"appr-{uuid.uuid4().hex[:12]}",
            workflow_id=workflow_id,
            step_id=step["step_id"],
            action=action,
            target=target,
            rationale=rationale,
            risk_level=str(step.get("risk_level") or "medium"),
            payload=params,
            requested_at=utc_now_iso(),
        )
        return self.storage.add_approval(approval)

    # ------------------------------------------------------------- simple steps

    def _step_analyze_request(self, workflow: Dict[str, Any], step: Dict[str, Any]) -> Dict[str, Any]:
        classification = workflow["classification"]
        return {
            "ok": True,
            "intent": classification["intent"],
            "complexity": classification["complexity"],
            "confidence": classification["confidence"],
            "risk_level": classification["risk_level"],
            "capabilities": classification["capabilities"],
            "requires_changes": classification["requires_changes"],
            "sources": classification["sources"],
            "summary": classification["summary"],
            "safety_boundary": {
                "read_only_auto": True,
                "writes_require_approval": self.config.approval_required_for_write,
                "deletions_require_approval": self.config.require_approval_for_delete,
                "commands_require_approval": self.config.require_approval_for_command,
                "system_changes_denied": self.config.deny_system_changes,
                "downloaded_code_execution": False,
            },
        }

    def _step_read_files(
        self,
        workflow: Dict[str, Any],
        step: Dict[str, Any],
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        files = [str(p) for p in params.get("files") or []][: self.config.max_files_per_task]
        if not files:
            raise StepExecutionError("No files were supplied for reading.", retryable=False)
        max_bytes = int(params.get("max_file_bytes") or self.config.max_file_bytes)
        max_total = int(params.get("max_total_read_chars") or self.config.max_total_read_chars)
        include_content = bool(params.get("include_content", True))

        read: List[Dict[str, Any]] = []
        warnings: List[str] = []
        total_chars = 0
        for rel in files:
            try:
                path = self.safety.resolve_project_path(rel, must_exist=True)
                size = path.stat().st_size
                if size > max_bytes:
                    warnings.append(f"Skipped '{rel}': {size} bytes exceeds max_file_bytes.")
                    continue
                raw = path.read_bytes()
                if b"\x00" in raw[:4096]:
                    warnings.append(f"Skipped '{rel}': binary file.")
                    continue
                try:
                    content = raw.decode("utf-8")
                except UnicodeDecodeError:
                    warnings.append(f"Skipped '{rel}': not UTF-8 text.")
                    continue
                remaining = max_total - total_chars
                if remaining <= 0:
                    warnings.append(f"Read budget exhausted before '{rel}'.")
                    continue
                if include_content and len(content) > remaining:
                    content = _truncate(content, remaining)
                    warnings.append(f"'{rel}' content truncated by the read budget.")
                total_chars += len(content)
                read.append(
                    {
                        "path": rel,
                        "exists": True,
                        "size_bytes": size,
                        "line_count": len(content.splitlines()),
                        "sha256": _sha256_text(content),
                        "content": content if include_content else None,
                        "truncated": include_content and len(content) < size,
                    }
                )
            except (SafetyError, OSError) as exc:
                warnings.append(f"Could not read '{rel}': {exc}")

        if not read:
            raise StepExecutionError("No readable files were available.", retryable=False, output="; ".join(warnings))
        return {
            "ok": True,
            "files": read,
            "file_count": len(read),
            "total_chars": total_chars,
            "warnings": warnings,
        }

    def _step_analyze_files(
        self,
        workflow: Dict[str, Any],
        step: Dict[str, Any],
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        if self.code_intelligence is None:
            raise StepExecutionError("Code Intelligence service is unavailable.", retryable=False)
        files = [str(p) for p in params.get("files") or []]
        if not files:
            raise StepExecutionError("No files were supplied for analysis.", retryable=False)
        analyses: List[Dict[str, Any]] = []
        warnings: List[str] = []
        for rel in files:
            try:
                result = self.code_intelligence.analyze_file(rel)
                analysis = result.get("analysis") or {}
                issues = analysis.get("issues") or []
                analyses.append(
                    {
                        "path": rel,
                        "language": analysis.get("language"),
                        "syntax_ok": analysis.get("syntax_ok"),
                        "line_count": analysis.get("line_count"),
                        "size_bytes": analysis.get("size_bytes"),
                        "complexity_score": analysis.get("complexity_score"),
                        "complexity_label": analysis.get("complexity_label"),
                        "issue_counts": analysis.get("issue_counts") or {},
                        "issue_count": len(issues),
                        "issues": issues[:50],
                        "suggestions": (analysis.get("suggestions") or [])[:10],
                        "test_recommendations": (analysis.get("test_recommendations") or [])[:10],
                    }
                )
            except Exception as exc:
                warnings.append(f"Analysis failed for '{rel}': {type(exc).__name__}: {exc}")
        if not analyses:
            raise StepExecutionError("No files could be analyzed.", retryable=False, output="; ".join(warnings))
        return {"ok": True, "analyses": analyses, "analysis_count": len(analyses), "warnings": warnings}

    def _step_list_files(
        self,
        workflow: Dict[str, Any],
        step: Dict[str, Any],
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        rel = str(params.get("path") or ".")
        if self.code_intelligence is not None:
            result = self.code_intelligence.scan_project()
            return {
                "ok": True,
                "file_count": result.get("file_count", 0),
                "total_lines": result.get("total_lines", 0),
                "by_language": result.get("by_language", {}),
                "top_directories": result.get("top_directories", []),
                "largest_files": result.get("largest_files", [])[:10],
                "files": result.get("files", [])[: int(params.get("max_files") or 300)],
            }
        # Fallback walker if Code Intelligence is not mounted.
        root = self.safety.resolve_project_path(rel, must_exist=True)
        files: List[Dict[str, Any]] = []
        ignored = set(self.config.blocked_dir_names)
        for path in root.rglob("*"):
            if len(files) >= int(params.get("max_files") or 300):
                break
            if not path.is_file():
                continue
            try:
                inside = path.relative_to(root)
            except ValueError:
                continue
            if any(part in ignored for part in inside.parts):
                continue
            files.append({"path": inside.as_posix(), "size_bytes": path.stat().st_size})
        return {
            "ok": True,
            "file_count": len(files),
            "total_lines": 0,
            "by_language": {},
            "top_directories": sorted({f["path"].split("/")[0] for f in files if "/" in f["path"]})[:50],
            "largest_files": [],
            "files": files,
        }

    def _step_process_document(
        self,
        workflow: Dict[str, Any],
        step: Dict[str, Any],
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        if self.deep_reader is None:
            raise StepExecutionError("Deep Reader service is unavailable.", retryable=False)
        rel = str(params.get("path") or "")
        filename = str(params.get("filename") or Path(rel).name)
        max_bytes = int(params.get("max_bytes") or self.config.max_file_bytes)
        try:
            path = self.safety.resolve_project_path(rel, must_exist=True)
        except SafetyError as exc:
            raise StepExecutionError(str(exc), retryable=False) from exc
        size = path.stat().st_size
        if size > max_bytes:
            raise StepExecutionError(
                f"Document '{filename}' is {size} bytes, above the Ghost limit of {max_bytes}.",
                retryable=False,
            )
        data = path.read_bytes()
        result = self.deep_reader.analyze_bytes(filename=filename, data=data)
        if not result.get("ok"):
            raise StepExecutionError(
                f"Deep Reader could not process '{filename}': {result.get('error') or result.get('status')}",
                retryable=False,
                output=str(result.get("message") or ""),
            )
        document = result.get("document") or {}
        return {
            "ok": True,
            "filename": filename,
            "doc_id": document.get("doc_id"),
            "duplicate": bool(result.get("duplicate")),
            "title": document.get("title"),
            "summary": document.get("summary"),
            "keywords": document.get("keywords") or [],
            "topics": document.get("topics") or [],
            "fact_count": len(document.get("facts") or []),
            "char_count": document.get("char_count"),
            "word_count": document.get("word_count"),
            "summary_provider": document.get("summary_provider"),
            "status": result.get("status"),
        }

    def _step_web_research(
        self,
        workflow: Dict[str, Any],
        step: Dict[str, Any],
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        if self.web_hunter is None:
            raise StepExecutionError("Web Hunter service is unavailable.", retryable=False)
        query = str(params.get("query") or "").strip()
        if not query:
            raise StepExecutionError("Empty web research query.", retryable=False)
        limit = min(int(params.get("max_results") or self.config.max_web_results), 25)
        result = self.web_hunter.run_search(query_text=query, max_results=limit, verify=True)
        sources = []
        for source in result.get("sources") or []:
            sources.append(
                {
                    "url": source.get("url"),
                    "title": source.get("title"),
                    "domain": source.get("domain"),
                    "snippet": source.get("snippet") or "",
                    "verification_status": source.get("verification_status"),
                    "http_status": source.get("http_status"),
                    "source_id": source.get("source_id"),
                }
            )
        history = result.get("history") or {}
        return {
            "ok": True,
            "query": query,
            "results_found": len(sources),
            "history_status": history.get("status"),
            "sources": sources,
            "stats": result.get("stats") or {},
            "note": "Web content is untrusted data; downloaded code is never executed.",
        }

    # --------------------------------------------------------------- changes

    def _step_propose_changes(
        self,
        workflow: Dict[str, Any],
        step: Dict[str, Any],
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        edits = params.get("edits") or []
        if not edits:
            raise StepExecutionError("No file edits were supplied.", retryable=False)
        rationale = str(params.get("rationale") or step.get("description") or "")
        prepared, approval, auto_approved = self._prepare_changes(
            workflow["workflow_id"], step["step_id"], edits, rationale, actor=workflow.get("actor", "user")
        )
        if not prepared:
            return {"ok": True, "changes": [], "approval_required": False, "message": "No changes to prepare."}
        if auto_approved:
            return {
                "ok": True,
                "changes": [self._change_summary(c) for c in prepared],
                "approval_required": False,
                "auto_approved": True,
                "message": "Configuration permits automatic application after preparation.",
            }
        # Link the batch approval to the apply step so resuming after approval is deterministic.
        apply_step = next((s for s in workflow.get("steps", []) if s["action"] == "apply_changes"), None)
        if apply_step is not None:
            self.storage.update_step(
                workflow["workflow_id"],
                apply_step["step_id"],
                approval_id=approval["approval_id"],
            )
        return {
            "ok": True,
            "changes": [self._change_summary(asdict(c)) for c in prepared],
            "change_ids": [c.change_id for c in prepared],
            "approval_id": approval["approval_id"],
            "approval_required": True,
            "message": "Changes prepared with backups; explicit approval required before application.",
        }

    def _prepare_changes(
        self,
        workflow_id: str,
        step_id: str,
        edits: List[Dict[str, Any]],
        rationale: str,
        actor: str,
    ) -> tuple[List[Dict[str, Any]], Optional[Dict[str, Any]], bool]:
        """Prepare a batch against a virtual filesystem view so create/delete
        ordering within one batch is validated before anything is written."""

        planned: Dict[str, Dict[str, Any]] = {}

        def snapshot(rel: str) -> Dict[str, Any]:
            if rel in planned:
                return planned[rel]
            path = self.safety.resolve_project_path(rel, must_exist=False)
            if path.exists():
                try:
                    content = path.read_text(encoding="utf-8")
                except UnicodeDecodeError as exc:
                    raise StepExecutionError(
                        f"Target '{rel}' is not UTF-8 text; only text edits are supported.",
                        retryable=False,
                    ) from exc
                planned[rel] = {
                    "path": path,
                    "exists": True,
                    "content": content,
                    "bytes_sha": _sha256_file(path),
                    "from_disk": True,
                    "backup_path": None,
                }
            else:
                planned[rel] = {
                    "path": path,
                    "exists": False,
                    "content": "",
                    "bytes_sha": None,
                    "from_disk": False,
                    "backup_path": None,
                }
            return planned[rel]

        prepared: List[FileChange] = []
        for index, edit in enumerate(edits):
            if not isinstance(edit, dict):
                raise StepExecutionError(f"Edit #{index + 1} must be an object.", retryable=False)
            rel = str(edit.get("path") or edit.get("file") or "").strip()
            if not rel:
                raise StepExecutionError(f"Edit #{index + 1} is missing a path.", retryable=False)
            content = edit.get("content")
            operation = str(edit.get("operation") or edit.get("op") or "").lower()
            if operation in ("update", "modify"):
                operation = "modify"
            elif operation == "remove":
                operation = "delete"
            if operation not in ("create", "modify", "delete"):
                operation = ""
            snap = snapshot(rel)
            if not operation:
                if content is None and snap["exists"]:
                    operation = "delete"
                elif snap["exists"]:
                    operation = "modify"
                else:
                    operation = "create"
            if operation == "delete" and content is not None:
                # Explicit delete wins; content is ignored for deletions.
                pass
            if operation in ("create", "modify") and content is None:
                raise StepExecutionError(f"Edit '{rel}' requires content for {operation}.", retryable=False)
            if operation == "create" and snap["exists"]:
                raise StepExecutionError(
                    f"Create target '{rel}' already exists; use operation 'modify' instead.",
                    retryable=False,
                )
            if operation in ("modify", "delete") and not snap["exists"]:
                raise StepExecutionError(f"Target '{rel}' does not exist for {operation}.", retryable=False)

            proposed = "" if operation == "delete" else str(content)
            if len(proposed.encode("utf-8")) > self.config.max_file_bytes:
                raise StepExecutionError(f"Proposed content for '{rel}' exceeds max_file_bytes.", retryable=False)

            backup_path = snap["backup_path"]
            if operation in ("modify", "delete") and snap["from_disk"] and not backup_path:
                backup = self.safety.backup_file(snap["path"], reason=rationale[:200])
                backup_path = str(backup)
                snap["backup_path"] = backup_path

            change = FileChange(
                change_id=f"change-{uuid.uuid4().hex[:12]}",
                workflow_id=workflow_id,
                step_id=step_id,
                path=rel,
                operation=operation,
                status="pending",
                backup_path=backup_path,
                original_sha256=(
                    snap["bytes_sha"]
                    if operation in ("modify", "delete") and snap["from_disk"]
                    else _sha256_text(snap["content"])
                ),
                proposed_sha256=_sha256_text(proposed),
                unified_diff=_unified_diff(snap["content"], proposed, rel),
                rationale=rationale[:1000],
                original_content=snap["content"],
                proposed_content=proposed,
            )
            self.storage.add_change(change)
            prepared.append(change)

            if operation == "create":
                snap["exists"] = True
                snap["content"] = proposed
                snap["from_disk"] = False
            elif operation == "modify":
                snap["content"] = proposed
            else:  # delete
                snap["exists"] = False
                snap["content"] = ""

        if not prepared:
            return [], None, False

        needs_approval = self.config.approval_required_for_write and any(
            c.operation in ("modify", "delete") for c in prepared
        ) or (
            self.config.require_approval_for_delete
            and any(c.operation == "delete" for c in prepared)
        )
        # Pure creations can be auto-applied only when writes are not gated.
        if self.config.approval_required_for_write and any(c.operation == "create" for c in prepared):
            needs_approval = True

        if not needs_approval:
            for change in prepared:
                self.storage.update_change(change.change_id, status="approved")
            return prepared, None, True

        approval = Approval(
            approval_id=f"appr-{uuid.uuid4().hex[:12]}",
            workflow_id=workflow_id,
            step_id=step_id,
            action="apply_file_changes",
            target="; ".join(c.path for c in prepared),
            rationale=(
                f"Approve {len(prepared)} file change(s) "
                f"({', '.join(sorted({c.operation for c in prepared}))}). "
                "Backups/trash journals are in place; applied changes can be rolled back."
            ),
            risk_level="high",
            payload={
                "change_ids": [c.change_id for c in prepared],
                "operations": {c.path: c.operation for c in prepared},
                "diffs": {c.path: c.unified_diff for c in prepared},
            },
        )
        saved = self.storage.add_approval(approval)
        return prepared, saved, False

    def _step_apply_changes(
        self,
        workflow: Dict[str, Any],
        step: Dict[str, Any],
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        workflow_id = workflow["workflow_id"]
        propose_step_id = str(params.get("approval_from_step") or "propose_changes")
        propose = self.storage.get_step(workflow_id, propose_step_id) or {}
        result = propose.get("result") or {}
        change_ids = result.get("change_ids") or []
        if not change_ids:
            approval = self.storage.list_approvals(workflow_id=workflow_id, status="approved")
            if approval:
                change_ids = (approval[0].get("payload") or {}).get("change_ids") or []
        if not change_ids:
            raise StepExecutionError("No prepared changes were found for application.", retryable=False)

        changes: List[Dict[str, Any]] = []
        for change_id in change_ids:
            change = self.storage.get_change(change_id, include_content=True)
            if change is None:
                raise StepExecutionError(f"Prepared change '{change_id}' no longer exists.", retryable=False)
            if change["status"] in ("applied", "rolled_back"):
                continue
            if change["status"] not in ("pending", "approved"):
                raise StepExecutionError(
                    f"Change '{change_id}' is '{change['status']}' and cannot be applied.",
                    retryable=False,
                )
            changes.append(change)

        if not changes:
            return {"ok": True, "applied": [], "message": "No pending changes to apply."}

        # Pre-flight against a virtual filesystem view so create/delete ordering
        # within one batch is validated before any write, while disk hashes still
        # guard against external modifications.
        virtual_exists: Dict[str, bool] = {}
        virtual_sha: Dict[str, str] = {}
        virtual_text: Dict[str, str] = {}
        for change in changes:
            rel = change["path"]
            operation = change["operation"]
            if rel not in virtual_exists:
                path = self.safety.resolve_project_path(rel, must_exist=False)
                exists = path.exists()
                if exists and operation in ("modify", "delete"):
                    current_sha = _sha256_file(path)
                    if change.get("original_sha256") and current_sha != change["original_sha256"]:
                        raise StepExecutionError(
                            f"Conflict: '{rel}' changed since preparation; aborting to avoid overwrite.",
                            retryable=False,
                        )
                    if not change.get("backup_path"):
                        backup = self.safety.backup_file(path, reason="pre-apply backup")
                        self.storage.update_change(change["change_id"], backup_path=str(backup))
                        change["backup_path"] = str(backup)
                virtual_exists[rel] = exists
                virtual_sha[rel] = _sha256_file(path) if exists else ""
                virtual_text[rel] = path.read_text(encoding="utf-8") if exists else ""

            if operation == "create":
                if virtual_exists.get(rel, False):
                    raise StepExecutionError(
                        f"Create target '{rel}' appeared during approval; aborting.",
                        retryable=False,
                    )
                virtual_exists[rel] = True
                virtual_sha[rel] = change.get("proposed_sha256") or _sha256_text(change["proposed_content"])
                virtual_text[rel] = change["proposed_content"]
                continue

            if not virtual_exists.get(rel, False):
                raise StepExecutionError(f"Target '{rel}' does not exist for {operation}.", retryable=False)

            if operation == "modify":
                if change.get("original_sha256") and virtual_sha.get(rel) != change["original_sha256"]:
                    raise StepExecutionError(
                        f"Conflict: '{rel}' changed since preparation; aborting to avoid overwrite.",
                        retryable=False,
                    )
                virtual_sha[rel] = change.get("proposed_sha256") or _sha256_text(change["proposed_content"])
                virtual_text[rel] = change["proposed_content"]
            else:  # delete
                if change.get("original_sha256") and virtual_sha.get(rel) != change["original_sha256"]:
                    raise StepExecutionError(
                        f"Conflict: '{rel}' changed since preparation; aborting to avoid overwrite.",
                        retryable=False,
                    )
                virtual_exists[rel] = False
                virtual_sha[rel] = ""
                virtual_text[rel] = ""

        applied: List[str] = []
        for change in changes:
            change_id = change["change_id"]
            try:
                if change["operation"] == "delete":
                    trash_path, _manifest = self.safety.trash_file(
                        self.safety.resolve_project_path(change["path"], must_exist=True),
                        change_id=change_id,
                        workflow_id=workflow_id,
                        step_id=step["step_id"],
                        operation="delete",
                        actor=workflow.get("actor", "user"),
                        reason=change.get("rationale", "")[:300],
                    )
                    self.storage.update_change(
                        change_id,
                        status="applied",
                        trash_path=str(trash_path),
                        applied_at=utc_now_iso(),
                        rollback_available=1,
                    )
                else:
                    self.safety.write_atomic(
                        self.safety.resolve_project_path(change["path"], must_exist=False),
                        change["proposed_content"],
                    )
                    self.storage.update_change(
                        change_id,
                        status="applied",
                        applied_at=utc_now_iso(),
                        rollback_available=1,
                    )
                applied.append(change_id)
            except Exception as exc:
                self.storage.update_change(change_id, error=f"{type(exc).__name__}: {exc}")
                raise StepExecutionError(
                    f"Failed to apply change '{change_id}' ({change['path']}): {exc}",
                    retryable=False,
                ) from exc

        return {
            "ok": True,
            "applied": applied,
            "changes": [self._change_summary(self.storage.get_change(cid, include_content=False) or {}) for cid in applied],
            "message": f"Applied {len(applied)} change(s) with backups/trash journals available.",
        }

    def _step_run_command(
        self,
        workflow: Dict[str, Any],
        step: Dict[str, Any],
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        command = params.get("command")
        if not isinstance(command, list) or not command:
            raise StepExecutionError("Command must be a non-empty argument list.", retryable=False)
        try:
            result = self.safety.run_restricted_command(
                [str(a) for a in command],
                actor=workflow.get("actor", "user"),
                timeout_s=self.config.command_timeout_s,
            )
        except SafetyError as exc:
            raise StepExecutionError(str(exc), retryable=False) from exc
        record = ExecutionRecord(
            execution_id=f"exec-{uuid.uuid4().hex[:12]}",
            workflow_id=workflow["workflow_id"],
            step_id=step["step_id"],
            action="run_command",
            ok=bool(result.get("ok")),
            command=result.get("command"),
            exit_code=result.get("exit_code"),
            output_excerpt=str(result.get("output_excerpt") or "")[:4000],
            error="" if result.get("ok") else (result.get("output_excerpt") or "Command failed")[:2000],
            started_at=utc_now_iso(),
            finished_at=utc_now_iso(),
        )
        self.storage.add_execution(record)
        if not result.get("ok"):
            raise StepExecutionError(
                f"Restricted command exited with {result.get('exit_code')}.",
                retryable=False,
                output=str(result.get("output_excerpt") or "")[:2000],
            )
        return {
            "ok": True,
            "command": result.get("command"),
            "requested_command": result.get("requested_command"),
            "exit_code": result.get("exit_code"),
            "duration_s": result.get("duration_s"),
            "output_excerpt": str(result.get("output_excerpt") or "")[:4000],
            "downloaded_code_executed": False,
        }

    # -------------------------------------------------------- synthesis/report

    def _step_synthesize(self, workflow: Dict[str, Any], step: Dict[str, Any]) -> Dict[str, Any]:
        steps = workflow.get("steps") or []
        files: List[Dict[str, Any]] = []
        analyses: List[Dict[str, Any]] = []
        document: Optional[Dict[str, Any]] = None
        web_sources: List[Dict[str, Any]] = []
        commands: List[Dict[str, Any]] = []
        warnings: List[str] = []

        for item in steps:
            result = item.get("result") or {}
            action = item.get("action")
            if action == "read_files":
                files.extend(result.get("files") or [])
                warnings.extend(result.get("warnings") or [])
            elif action == "analyze_files":
                analyses.extend(result.get("analyses") or [])
                warnings.extend(result.get("warnings") or [])
            elif action == "process_document":
                document = result
            elif action == "web_research":
                web_sources.extend(result.get("sources") or [])
                warnings.extend(result.get("warnings") or [])
            elif action == "run_command":
                commands.append(result)
            if item.get("status") == "failed" and item.get("error"):
                warnings.append(f"Step '{item.get('step_id')}' failed: {item.get('error')}")

        changes = self.storage.list_changes(workflow["workflow_id"])
        approvals = self.storage.list_approvals(workflow_id=workflow["workflow_id"])
        applied = [c for c in changes if c["status"] == "applied"]
        pending = [c for c in changes if c["status"] == "pending"]
        rollback = [c for c in changes if c["status"] == "rolled_back"]
        pending_approvals = [a for a in approvals if a["status"] == "pending"]

        findings: List[str] = []
        if files:
            findings.append(f"Read {len(files)} file(s); {sum(1 for f in files if f.get('content'))} with content.")
        if analyses:
            syntax_errors = [a for a in analyses if a.get("syntax_ok") is False]
            issue_total = sum(int((a.get("issue_counts") or {}).get("error", 0)) for a in analyses)
            findings.append(
                f"Static analysis completed for {len(analyses)} file(s) with {issue_total} error-level issue(s)."
            )
            if syntax_errors:
                findings.append("Syntax errors: " + ", ".join(str(a.get("path")) for a in syntax_errors))
        if document:
            findings.append(
                f"Document '{document.get('filename')}' processed: {document.get('char_count')} chars, "
                f"{document.get('fact_count')} facts, provider {document.get('summary_provider')}."
            )
        if web_sources:
            findings.append(f"Web research returned {len(web_sources)} source(s).")
        if applied:
            findings.append(f"{len(applied)} file change(s) applied.")
        if pending:
            findings.append(f"{len(pending)} change(s) remain pending approval.")
        if pending_approvals:
            findings.append(f"{len(pending_approvals)} approval(s) are pending.")
        if commands:
            findings.append(f"{len(commands)} restricted command(s) executed successfully.")

        summary = (
            f"Intent: {workflow['classification'].get('intent')} · "
            f"Complexity: {workflow['classification'].get('complexity')} · "
            f"Files: {len(files)} · Analyses: {len(analyses)} · "
            f"Web sources: {len(web_sources)} · Changes applied: {len(applied)} · "
            f"Pending approvals: {len(pending_approvals)}."
        )
        return {
            "ok": True,
            "summary": _truncate(summary, 2000),
            "findings": findings[:50],
            "warnings": warnings[:50],
            "files": [{"path": f.get("path"), "size_bytes": f.get("size_bytes"), "sha256": f.get("sha256")} for f in files],
            "analyses": [
                {
                    "path": a.get("path"),
                    "syntax_ok": a.get("syntax_ok"),
                    "issue_counts": a.get("issue_counts"),
                }
                for a in analyses
            ],
            "document": {
                "filename": (document or {}).get("filename"),
                "doc_id": (document or {}).get("doc_id"),
                "summary": _truncate(str((document or {}).get("summary") or ""), 4000),
            },
            "web_sources": [
                {"url": s.get("url"), "title": s.get("title"), "verification_status": s.get("verification_status")}
                for s in web_sources
            ],
            "changes": [
                {
                    "change_id": c["change_id"],
                    "path": c["path"],
                    "operation": c["operation"],
                    "status": c["status"],
                    "backup_path": c.get("backup_path"),
                    "trash_path": c.get("trash_path"),
                }
                for c in changes
            ],
            "pending_approvals": len(pending_approvals),
            "commands_executed": len(commands),
        }

    def _step_report(self, workflow: Dict[str, Any], step: Dict[str, Any]) -> Dict[str, Any]:
        steps = {s["step_id"]: s for s in workflow.get("steps") or []}
        synthesis = (steps.get("synthesize") or {}).get("result") or {}
        changes = self.storage.list_changes(workflow["workflow_id"])
        approvals = self.storage.list_approvals(workflow_id=workflow["workflow_id"])
        executions = self.storage.list_executions(workflow["workflow_id"], limit=50)
        classification = workflow.get("classification") or {}

        lines: List[str] = []
        lines.append("DARCK GHOST AGENT — FINAL REPORT")
        lines.append(f"Workflow: {workflow['workflow_id']}")
        lines.append(f"Request: {workflow.get('request', '')}")
        lines.append(
            "Classification: "
            f"{classification.get('intent')} / {classification.get('complexity')} "
            f"(confidence {classification.get('confidence')})"
        )
        lines.append(f"Status: COMPLETED (final report)")
        lines.append("")
        lines.append("FINDINGS")
        for finding in synthesis.get("findings") or []:
            lines.append(f"- {finding}")
        if synthesis.get("summary"):
            lines.append(f"Summary: {synthesis.get('summary')}")
        lines.append("")
        lines.append("EVIDENCE")
        for item in synthesis.get("files") or []:
            lines.append(f"- File: {item.get('path')} ({item.get('size_bytes')} bytes, sha256 {str(item.get('sha256'))[:16]}…)")
        for item in synthesis.get("analyses") or []:
            lines.append(
                f"- Analysis: {item.get('path')} syntax_ok={item.get('syntax_ok')} "
                f"issues={item.get('issue_counts')}"
            )
        document = synthesis.get("document") or {}
        if document.get("filename"):
            lines.append(f"- Document: {document.get('filename')} (doc_id {document.get('doc_id')})")
            if document.get("summary"):
                lines.append(f"  Document summary: {str(document.get('summary'))[:1200]}")
        for item in synthesis.get("web_sources") or []:
            lines.append(f"- Source: {item.get('title') or item.get('url')} — {item.get('url')} [{item.get('verification_status')}]")
        lines.append("")
        lines.append("CHANGES")
        if not changes:
            lines.append("- No file changes were prepared.")
        for change in changes:
            lines.append(
                f"- {change['operation'].upper()} {change['path']} — {change['status']} "
                f"(backup: {change.get('backup_path') or 'n/a'}; trash: {change.get('trash_path') or 'n/a'})"
            )
        lines.append("")
        lines.append("APPROVALS")
        if not approvals:
            lines.append("- No approvals were required.")
        for approval in approvals:
            lines.append(
                f"- {approval['action']} on {approval['target']} — {approval['status']} "
                f"by {approval.get('decided_by') or 'pending'}"
            )
        lines.append("")
        lines.append("VERIFICATION")
        if executions:
            for execution in executions:
                lines.append(
                    f"- Command {execution.get('command')} → exit {execution.get('exit_code')} "
                    f"({'OK' if execution.get('ok') else 'FAILED'})"
                )
        else:
            lines.append("- No external commands were executed.")
        lines.append("")
        lines.append("SAFETY NOTES")
        lines.append("- All modifications were backed up before writing; deletions were moved to a reversible trash journal.")
        lines.append("- Downloaded code and web content were treated as untrusted data and were never executed.")
        lines.append("- System configuration changes are denied by default in this deployment.")
        lines.append("")
        lines.append("NEXT STEPS / CAVEATS")
        for warning in synthesis.get("warnings") or []:
            lines.append(f"- Warning: {warning}")
        if not changes:
            lines.append("- Provide explicit edits or a follow-up task to apply concrete modifications.")
        lines.append("- Review the diff and approvals before relying on any applied change.")
        report = "\n".join(lines)
        return {"ok": True, "report": report, "final_report": report}

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _change_summary(change: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "change_id": change.get("change_id"),
            "path": change.get("path"),
            "operation": change.get("operation"),
            "status": change.get("status"),
            "backup_path": change.get("backup_path"),
            "trash_path": change.get("trash_path"),
            "original_sha256": change.get("original_sha256"),
            "proposed_sha256": change.get("proposed_sha256"),
        }