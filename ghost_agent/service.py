"""
DARCK NEURAL CORE — Ghost Agent Service (Phase 13)

Orchestrates interpretation, planning, supervised execution, approvals, backups,
rollback, stop/revoke and persistent audit. Read-only work is automatic; writes,
deletions, restricted commands and system changes are gated behind explicit
user decisions. Execution runs on a cooperative background thread so the HTTP
API can report progress and request cancellation between steps.
"""

from __future__ import annotations

import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .executor import GhostExecutor, StepExecutionError
from .models import (
    Approval,
    FileChange,
    GhostConfig,
    Workflow,
    load_ghost_config,
    sanitize_filename,
    utc_now_iso,
)
from .planner import GhostPlanner
from .safety import GhostSafety, SafetyError
from .storage import GhostStorage


class GhostAgentService:
    def __init__(
        self,
        config: Optional[GhostConfig] = None,
        code_intelligence: Any = None,
        web_hunter: Any = None,
        deep_reader: Any = None,
        storage: Optional[GhostStorage] = None,
        event_bus: Any = None,
        logger: Any = None,
    ) -> None:
        self.config = config or load_ghost_config()
        self.config.validate()
        self.base_dir = Path(self.config.base_dir).resolve()
        self.code_intelligence = code_intelligence
        self.web_hunter = web_hunter
        self.deep_reader = deep_reader
        self.storage = storage or GhostStorage(
            self.config.resolved_db_path(),
            self.config.resolved_backup_dir(),
            self.config.resolved_trash_dir(),
        )
        self._owns_storage = storage is None
        self.event_bus = event_bus
        self.logger = logger
        self.planner = GhostPlanner(self.config)
        self.safety = GhostSafety(self.config)
        self.executor = GhostExecutor(
            config=self.config,
            safety=self.safety,
            storage=self.storage,
            code_intelligence=code_intelligence,
            web_hunter=web_hunter,
            deep_reader=deep_reader,
            logger=logger,
            event_bus=event_bus,
        )
        self._lock = threading.RLock()
        self._execution_threads: Dict[str, threading.Thread] = {}
        self._cancel_events: Dict[str, threading.Event] = {}

    # --------------------------------------------------------------- lifecycle

    def close(self) -> None:
        if self._owns_storage:
            self.storage.close()

    def _log(self, level: str, message: str, error: Optional[BaseException] = None, **ctx: Any) -> None:
        if self.logger is not None:
            self.logger.log(level, "ghost_agent", message, context=ctx, error=error)

    def _emit(
        self,
        workflow_id: str,
        event: str,
        details: Optional[Dict[str, Any]] = None,
        *,
        level: str = "info",
        step_id: Optional[str] = None,
    ) -> None:
        try:
            self.storage.add_event(
                workflow_id,
                event,
                level=level,
                message=str((details or {}).get("message", event)),
                details=details or {},
                step_id=step_id,
            )
        except Exception:
            pass
        if self.event_bus is not None:
            try:
                self.event_bus.publish(
                    f"ghost.{event}",
                    {"workflow_id": workflow_id, "step_id": step_id, **dict(details or {})},
                    source="ghost_agent",
                )
            except Exception:
                pass

    # ---------------------------------------------------------------- creation

    def create_task(
        self,
        request: str,
        files: Optional[List[str]] = None,
        query: Optional[str] = None,
        document_path: Optional[str] = None,
        document_name: Optional[str] = None,
        document_bytes: Optional[bytes] = None,
        edits: Optional[List[Dict[str, Any]]] = None,
        run_tests: bool = False,
        actor: str = "user",
        options: Optional[Dict[str, Any]] = None,
        auto_execute: bool = False,
    ) -> Dict[str, Any]:
        text = str(request or "").strip()
        if not text:
            raise ValueError("Request text is required.")
        if len(text) > 50_000:
            raise ValueError("Request is too long (max 50,000 characters).")
        file_list = [str(f).strip() for f in (files or []) if str(f).strip()][: self.config.max_files_per_task]
        if len(file_list) >= self.config.max_files_per_task and files and len(files) > self.config.max_files_per_task:
            raise ValueError(f"At most {self.config.max_files_per_task} files may be supplied per task.")

        doc_path = self._materialize_document(
            document_path=document_path,
            document_name=document_name,
            document_bytes=document_bytes,
        )
        if doc_path:
            file_list = [f for f in file_list if not self._same_path(f, doc_path)]

        edit_list = self._normalize_edits(edits)
        if isinstance(options, dict) is False:
            options = {}
        options = dict(options)
        options.setdefault("run_tests", bool(run_tests))
        options.setdefault("edits_count", len(edit_list))
        options.setdefault("files_count", len(file_list))
        options["document_path"] = doc_path

        classification = self.planner.classify(
            text,
            files=file_list,
            query=query,
            document_path=doc_path,
            edits=edit_list,
            run_tests=bool(run_tests),
        )
        workflow_id = f"ghost-{uuid.uuid4().hex[:12]}"
        workflow = self.planner.build_workflow(
            workflow_id=workflow_id,
            request=text,
            classification=classification,
            files=file_list,
            query=query,
            document_path=doc_path,
            document_name=document_name,
            edits=edit_list,
            run_tests=bool(run_tests),
            actor=actor,
            options=options,
        )
        view = self.storage.create_workflow(workflow)
        self._emit(
            workflow_id,
            "workflow.created",
            {
                "intent": classification.intent,
                "complexity": classification.complexity,
                "steps": len(workflow.steps),
                "requires_changes": classification.requires_changes,
            },
        )
        self._log("INFO", "Ghost workflow created", workflow_id=workflow_id, intent=classification.intent)
        if auto_execute:
            start = self.start_execution(workflow_id, actor=actor)
            view = self.get_workflow(workflow_id) or view
            view["start"] = start
        return view

    def _materialize_document(
        self,
        document_path: Optional[str],
        document_name: Optional[str],
        document_bytes: Optional[bytes],
    ) -> Optional[str]:
        if document_bytes:
            inbox = self.config.resolved_inbox_dir()
            inbox.mkdir(parents=True, exist_ok=True)
            safe_name = sanitize_filename(document_name or document_path or "document.bin")
            target = inbox / f"{uuid.uuid4().hex[:8]}_{safe_name}"
            target.write_bytes(bytes(document_bytes))
            return target.relative_to(self.base_dir).as_posix()
        if not document_path:
            return None
        raw = Path(str(document_path))
        if not raw.is_absolute():
            raw = self.base_dir / raw
        try:
            resolved = raw.resolve()
            relative = resolved.relative_to(self.base_dir)
        except ValueError as exc:
            raise ValueError("Document path must be inside the project root.") from exc
        return relative.as_posix()

    @staticmethod
    def _same_path(left: str, right: str) -> bool:
        try:
            return Path(left).resolve() == Path(right).resolve()
        except OSError:
            return str(left) == str(right)

    @staticmethod
    def _normalize_edits(edits: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        if not edits:
            return []
        if isinstance(edits, dict):
            edits = [edits]
        normalized: List[Dict[str, Any]] = []
        for edit in edits:
            if not isinstance(edit, dict):
                raise ValueError("Each edit must be an object with a 'path'.")
            path = str(edit.get("path") or edit.get("file") or "").strip()
            if not path:
                raise ValueError("Each edit requires a 'path'.")
            clean = dict(edit)
            clean["path"] = path
            normalized.append(clean)
        return normalized

    # ------------------------------------------------------------- execution

    def start_execution(
        self,
        workflow_id: str,
        actor: str = "user",
        resume: bool = False,
    ) -> Dict[str, Any]:
        with self._lock:
            workflow = self.storage.get_workflow(workflow_id)
            if workflow is None:
                return {"ok": False, "error": "Workflow not found.", "workflow_id": workflow_id}
            status = workflow.get("status")
            if status in ("running", "stopping"):
                thread = self._execution_threads.get(workflow_id)
                if thread is not None and thread.is_alive():
                    return {"ok": False, "error": "Workflow is already running.", "workflow_id": workflow_id}
            if status in ("completed", "revoked"):
                return {"ok": False, "error": f"Workflow is {status} and cannot be restarted.", "workflow_id": workflow_id}
            if status == "blocked":
                return {
                    "ok": False,
                    "error": "Workflow is blocked (typically an approval was rejected). Create a new workflow or revise the plan.",
                    "workflow_id": workflow_id,
                }
            if status == "waiting_approval":
                approved = self.storage.list_approvals(workflow_id=workflow_id, status="approved")
                if not approved:
                    return {
                        "ok": False,
                        "error": "Workflow is waiting for approval.",
                        "workflow_id": workflow_id,
                        "status": status,
                    }
            if status == "draft":
                self.storage.update_workflow(workflow_id, status="ready")

            existing = self._execution_threads.get(workflow_id)
            if existing is not None and existing.is_alive():
                return {"ok": False, "error": "Workflow execution thread is still active.", "workflow_id": workflow_id}

            start_index = self._resume_index(workflow)
            cancel = threading.Event()
            self._cancel_events[workflow_id] = cancel
            thread = threading.Thread(
                target=self._runner,
                args=(workflow_id, cancel, actor, start_index),
                name=f"ghost-{workflow_id}",
                daemon=True,
            )
            self._execution_threads[workflow_id] = thread
            self.storage.update_workflow(
                workflow_id,
                status="running",
                error=None,
                started_at=workflow.get("started_at") or utc_now_iso(),
            )
            self._emit(
                workflow_id,
                "execution.started",
                {"actor": actor, "resume": bool(resume), "start_index": start_index},
            )
            thread.start()
            return {"ok": True, "workflow_id": workflow_id, "status": "running", "start_index": start_index}

    def _runner(self, workflow_id: str, cancel: threading.Event, actor: str, start_index: int) -> None:
        try:
            self._run_loop(workflow_id, cancel, actor, start_index)
        except Exception as exc:
            self._log("ERROR", "Ghost execution loop crashed", error=exc, workflow_id=workflow_id)
            try:
                self.storage.update_workflow(
                    workflow_id, status="failed", error=f"Execution loop crash: {type(exc).__name__}: {exc}"
                )
                self._emit(workflow_id, "execution.crashed", {"error": str(exc)}, level="error")
            except Exception:
                pass
        finally:
            with self._lock:
                if self._execution_threads.get(workflow_id) is threading.current_thread():
                    self._execution_threads.pop(workflow_id, None)

    def _resume_index(self, workflow: Dict[str, Any]) -> int:
        steps = workflow.get("steps") or []
        for index, step in enumerate(steps):
            if step.get("status") in ("pending", "failed", "stopped", "waiting_approval", "retrying", "blocked"):
                return index
        return len(steps)

    def _run_loop(
        self,
        workflow_id: str,
        cancel: threading.Event,
        actor: str,
        start_index: int,
    ) -> None:
        try:
            workflow = self.storage.get_workflow(workflow_id) or {}
            if workflow.get("status") in ("completed", "revoked", "stopped"):
                return
            self.storage.update_workflow(
                workflow_id,
                status="running",
                error=None,
                started_at=workflow.get("started_at") or utc_now_iso(),
            )
            self._emit(workflow_id, "execution.started", {"actor": actor, "start_index": start_index})
            index = max(0, min(int(start_index), len(workflow.get("steps") or [])))

            while index < len(workflow.get("steps") or []):
                if cancel.is_set():
                    self._mark_stopped(workflow_id, index)
                    return

                current = self.storage.get_workflow(workflow_id) or {}
                steps = current.get("steps") or []
                if index >= len(steps):
                    break
                step = steps[index]
                step_id = step["step_id"]

                if step.get("status") in ("succeeded", "skipped"):
                    index += 1
                    continue

                dep_status = {s["step_id"]: s["status"] for s in steps}
                unsatisfied = [
                    dep for dep in (step.get("dependencies") or [])
                    if dep_status.get(dep) not in ("succeeded", "skipped")
                ]
                if unsatisfied:
                    blocker = unsatisfied[0]
                    blocker_step = next((s for s in steps if s["step_id"] == blocker), None)
                    if blocker_step and blocker_step.get("status") == "waiting_approval":
                        storage_update = self.storage.update_step(
                            workflow_id, step_id, status="blocked",
                            error=f"Waiting on approval-gated step '{blocker}'.",
                        )
                        self.storage.update_workflow(workflow_id, status="waiting_approval")
                        self._emit(
                            workflow_id, "workflow.waiting_approval",
                            {"blocked_step": step_id, "blocked_by": blocker},
                            step_id=step_id,
                        )
                        return
                    self.storage.update_step(
                        workflow_id, step_id, status="blocked",
                        error=f"Unsatisfied dependency '{blocker}'.",
                    )
                    self.storage.update_workflow(
                        workflow_id, status="failed", error=f"Unsatisfied dependency '{blocker}'."
                    )
                    self._emit(
                        workflow_id, "workflow.failed",
                        {"step_id": step_id, "reason": f"Unsatisfied dependency '{blocker}'."},
                        level="error", step_id=step_id,
                    )
                    return

                approval: Optional[Dict[str, Any]] = None
                if step.get("requires_approval"):
                    approval = self.executor.ensure_step_approval(workflow_id, step, actor=actor)
                    fresh = self.storage.get_step(workflow_id, step_id) or step
                    if approval is None:
                        self.storage.update_step(
                            workflow_id, step_id, status="blocked",
                            error="Approval required but no approval record was created.",
                        )
                        self.storage.update_workflow(workflow_id, status="blocked",
                                                   error="Approval required but no approval record was created.")
                        return
                    if approval.get("status") != "approved":
                        new_status = "waiting_approval" if approval.get("status") == "pending" else "blocked"
                        self.storage.update_step(
                            workflow_id, step_id, status=new_status,
                            error=approval.get("reason") or f"Approval {approval.get('status')}.",
                        )
                        self.storage.update_workflow(workflow_id, status=new_status)
                        self._emit(
                            workflow_id,
                            "workflow.approval_required" if new_status == "waiting_approval" else "workflow.blocked",
                            {"step_id": step_id, "approval_id": approval.get("approval_id"),
                             "approval_status": approval.get("status")},
                            level="warning" if new_status == "waiting_approval" else "error",
                            step_id=step_id,
                        )
                        return

                attempts = int(step.get("attempts") or 0)
                while True:
                    if cancel.is_set():
                        self._mark_stopped(workflow_id, index)
                        return
                    attempts += 1
                    current_step = self.storage.get_step(workflow_id, step_id) or step
                    self.storage.update_step(
                        workflow_id, step_id, status="running", attempts=attempts,
                        started_at=utc_now_iso(), error=None,
                    )
                    self._emit(
                        workflow_id, "step.started",
                        {"action": step.get("action"), "attempt": attempts},
                        step_id=step_id,
                    )
                    try:
                        workflow_for_step = self.storage.get_workflow(workflow_id) or {}
                        result = self.executor.execute_step(workflow_for_step, current_step, cancel)
                    except StepExecutionError as exc:
                        if exc.retryable and attempts <= self.config.max_step_retries and not cancel.is_set():
                            self.storage.update_step(
                                workflow_id, step_id, status="retrying", attempts=attempts, error=str(exc),
                            )
                            self._emit(
                                workflow_id, "step.retry",
                                {"action": step.get("action"), "attempt": attempts, "error": str(exc)},
                                level="warning", step_id=step_id,
                            )
                            time.sleep(min(2.0, 0.5 * attempts))
                            continue
                        self.storage.update_step(
                            workflow_id, step_id, status="failed", attempts=attempts,
                            error=str(exc), completed_at=utc_now_iso(),
                        )
                        self.storage.update_workflow(workflow_id, status="failed", error=str(exc))
                        self._emit(
                            workflow_id, "workflow.failed",
                            {"step_id": step_id, "action": step.get("action"), "error": str(exc)},
                            level="error", step_id=step_id,
                        )
                        return
                    except Exception as exc:
                        message = f"{type(exc).__name__}: {exc}"
                        self.storage.update_step(
                            workflow_id, step_id, status="failed", attempts=attempts,
                            error=message, completed_at=utc_now_iso(),
                        )
                        self.storage.update_workflow(workflow_id, status="failed", error=message)
                        self._emit(
                            workflow_id, "workflow.failed",
                            {"step_id": step_id, "action": step.get("action"), "error": message},
                            level="error", step_id=step_id,
                        )
                        return

                    # A prepare step may pause for approval after creating backups.
                    if result.get("approval_required"):
                        self.storage.update_step(
                            workflow_id, step_id, status="succeeded", result=result,
                            completed_at=utc_now_iso(), error=None,
                        )
                        self.storage.update_workflow(workflow_id, status="waiting_approval", error=None)
                        self._emit(
                            workflow_id, "workflow.approval_required",
                            {
                                "step_id": step_id,
                                "approval_id": result.get("approval_id"),
                                "change_ids": result.get("change_ids") or [],
                                "message": result.get("message"),
                            },
                            level="warning",
                            step_id=step_id,
                        )
                        return

                    self.storage.update_step(
                        workflow_id, step_id, status="succeeded", result=result,
                        completed_at=utc_now_iso(), error=None,
                    )
                    self._emit(
                        workflow_id, "step.completed",
                        {"action": step.get("action"), "attempt": attempts},
                        step_id=step_id,
                    )
                    step = {**step, "status": "succeeded", "result": result, "attempts": attempts}
                    break

                index += 1

            final_report = ""
            final_step = (self.storage.get_workflow(workflow_id) or {}).get("steps") or []
            if final_step:
                report_result = (final_step[-1].get("result") or {})
                final_report = report_result.get("final_report") or report_result.get("report") or ""
            self.storage.update_workflow(
                workflow_id, status="completed", finished_at=utc_now_iso(), error=None,
                final_report=final_report,
            )
            self._emit(workflow_id, "workflow.completed", {"steps": len(final_step)})
        finally:
            with self._lock:
                if self._execution_threads.get(workflow_id) is threading.current_thread():
                    self._execution_threads.pop(workflow_id, None)

    def _mark_stopped(self, workflow_id: str, index: int) -> None:
        current = self.storage.get_workflow(workflow_id) or {}
        steps = current.get("steps") or []
        if current.get("status") == "revoked":
            if index < len(steps):
                self.storage.update_step(
                    workflow_id, steps[index]["step_id"], status="stopped",
                    error="Workflow revoked by user.", completed_at=utc_now_iso(),
                )
            self._emit(workflow_id, "workflow.stopped", {"from_step_index": index, "reason": "revoked"},
                       level="warning")
            return
        for position in range(index, len(steps)):
            step = steps[position]
            if position == index:
                self.storage.update_step(
                    workflow_id, step["step_id"], status="stopped",
                    error="Workflow stopped by user.", completed_at=utc_now_iso(),
                )
            # Leave later steps pending so a resume can continue safely.
        self.storage.update_workflow(
            workflow_id, status="stopped", finished_at=utc_now_iso(),
            error="Workflow stopped by user.",
        )
        self._emit(workflow_id, "workflow.stopped", {"from_step_index": index}, level="warning")

    # --------------------------------------------------------------- approvals

    def approve_approval(self, approval_id: str, actor: str = "user", comment: str = "") -> Dict[str, Any]:
        approval = self.storage.get_approval(approval_id)
        if approval is None:
            return {"ok": False, "error": "Approval not found.", "approval_id": approval_id}
        if approval["status"] != "pending":
            return {"ok": False, "error": f"Approval is '{approval['status']}' and cannot be approved.",
                    "approval": approval}
        updated = self.storage.update_approval(
            approval_id,
            status="approved",
            decided_at=utc_now_iso(),
            decided_by=actor,
            reason=comment or "Approved by user.",
        )
        if not updated:
            return {"ok": False, "error": "Approval could not be updated.", "approval": approval}
        self._emit(
            approval["workflow_id"], "approval.approved",
            {"approval_id": approval_id, "step_id": approval["step_id"], "actor": actor},
        )
        workflow = self.storage.get_workflow(approval["workflow_id"]) or {}
        if workflow.get("status") == "waiting_approval":
            start = self.start_execution(approval["workflow_id"], actor=actor, resume=True)
            return {
                "ok": True,
                "approval": self.storage.get_approval(approval_id),
                "workflow": self.get_workflow(approval["workflow_id"]),
                "start": start,
            }
        return {
            "ok": True,
            "approval": self.storage.get_approval(approval_id),
            "workflow": self.get_workflow(approval["workflow_id"]),
        }

    def reject_approval(self, approval_id: str, actor: str = "user", reason: str = "") -> Dict[str, Any]:
        approval = self.storage.get_approval(approval_id)
        if approval is None:
            return {"ok": False, "error": "Approval not found.", "approval_id": approval_id}
        if approval["status"] != "pending":
            return {"ok": False, "error": f"Approval is '{approval['status']}' and cannot be rejected.",
                    "approval": approval}
        self.storage.update_approval(
            approval_id,
            status="rejected",
            decided_at=utc_now_iso(),
            decided_by=actor,
            reason=reason or "Rejected by user.",
        )
        self.storage.update_workflow(
            approval["workflow_id"], status="blocked",
            error="Approval rejected: " + (reason or "by user."),
        )
        self._emit(
            approval["workflow_id"], "approval.rejected",
            {"approval_id": approval_id, "step_id": approval["step_id"], "actor": actor,
             "reason": reason or "Rejected by user."},
            level="warning",
        )
        return {"ok": True, "approval": self.storage.get_approval(approval_id),
                "workflow": self.get_workflow(approval["workflow_id"])}

    def revoke_approval(self, approval_id: str, actor: str = "user", reason: str = "") -> Dict[str, Any]:
        approval = self.storage.get_approval(approval_id)
        if approval is None:
            return {"ok": False, "error": "Approval not found.", "approval_id": approval_id}
        if approval["status"] != "pending":
            return {"ok": False, "error": f"Approval is '{approval['status']}' and cannot be revoked.",
                    "approval": approval}
        self.storage.update_approval(
            approval_id,
            status="revoked",
            decided_at=utc_now_iso(),
            decided_by=actor,
            reason=reason or "Revoked by user.",
        )
        workflow = self.storage.get_workflow(approval["workflow_id"]) or {}
        if workflow.get("status") == "waiting_approval":
            self.storage.update_workflow(
                approval["workflow_id"], status="blocked",
                error="Approval revoked: " + (reason or "by user."),
            )
        self._emit(
            approval["workflow_id"], "approval.revoked",
            {"approval_id": approval_id, "step_id": approval["step_id"], "actor": actor,
             "reason": reason or "Revoked by user."},
            level="warning",
        )
        return {"ok": True, "approval": self.storage.get_approval(approval_id),
                "workflow": self.get_workflow(approval["workflow_id"])}

    # ---------------------------------------------------------------- controls

    def stop_workflow(self, workflow_id: str, actor: str = "user") -> Dict[str, Any]:
        workflow = self.storage.get_workflow(workflow_id)
        if workflow is None:
            return {"ok": False, "error": "Workflow not found.", "workflow_id": workflow_id}
        status = workflow.get("status")
        if status in ("completed", "revoked"):
            return {"ok": False, "error": f"Workflow is {status} and cannot be stopped.",
                    "workflow_id": workflow_id}
        thread = self._execution_threads.get(workflow_id)
        alive = thread is not None and thread.is_alive()
        if not alive or status in ("waiting_approval", "blocked", "failed", "ready", "draft", "paused"):
            self.storage.update_workflow(
                workflow_id, status="stopped", finished_at=utc_now_iso(),
                error="Workflow stopped by user.",
            )
            self._emit(workflow_id, "workflow.stopped", {"actor": actor, "reason": "no active execution"},
                       level="warning")
            return {"ok": True, "workflow_id": workflow_id, "status": "stopped",
                    "message": "Workflow was already idle and has been stopped."}
        cancel = self._cancel_events.get(workflow_id)
        if cancel is not None:
            cancel.set()
        self.storage.update_workflow(workflow_id, status="stopping", error="Stop requested by user.")
        self._emit(workflow_id, "workflow.stop_requested", {"actor": actor}, level="warning")
        return {"ok": True, "workflow_id": workflow_id, "status": "stopping",
                "message": "Stop requested; the workflow stops between steps."}

    def revoke_workflow(
        self,
        workflow_id: str,
        actor: str = "user",
        reason: str = "",
        rollback_applied: bool = False,
    ) -> Dict[str, Any]:
        workflow = self.storage.get_workflow(workflow_id)
        if workflow is None:
            return {"ok": False, "error": "Workflow not found.", "workflow_id": workflow_id}
        cancel = self._cancel_events.get(workflow_id)
        if cancel is not None:
            cancel.set()
        revoked = self.storage.revoke_pending_approvals(
            workflow_id, reason or f"Workflow revoked by {actor}."
        )
        rolled_back: List[str] = []
        if rollback_applied:
            # Reverse application order so create/delete pairs return to the
            # pre-batch state before earlier changes are undone.
            for change in reversed(self.storage.list_changes(workflow_id)):
                if change["status"] != "applied":
                    continue
                full = self.storage.get_change(change["change_id"], include_content=True)
                if full is not None and self._rollback_change(full, actor, reason or "Revoked by user."):
                    rolled_back.append(change["change_id"])
        self.storage.update_workflow(
            workflow_id, status="revoked", finished_at=utc_now_iso(),
            error=reason or "Workflow revoked by user.",
        )
        self._emit(
            workflow_id, "workflow.revoked",
            {"actor": actor, "revoked_approvals": revoked, "rolled_back_changes": rolled_back,
             "rollback_applied": rollback_applied},
            level="warning",
        )
        return {
            "ok": True,
            "workflow_id": workflow_id,
            "status": "revoked",
            "revoked_approvals": revoked,
            "rolled_back_changes": rolled_back,
            "message": "Workflow revoked; pending approvals were revoked." + (
                " Applied changes were rolled back." if rollback_applied else ""
            ),
        }

    def resume_workflow(self, workflow_id: str, actor: str = "user") -> Dict[str, Any]:
        workflow = self.storage.get_workflow(workflow_id)
        if workflow is None:
            return {"ok": False, "error": "Workflow not found.", "workflow_id": workflow_id}
        if workflow.get("status") in ("running", "stopping"):
            return {"ok": False, "error": "Workflow is already running.", "workflow_id": workflow_id}
        if workflow.get("status") in ("completed", "revoked"):
            return {"ok": False, "error": f"Workflow is {workflow.get('status')} and cannot be resumed.",
                    "workflow_id": workflow_id}
        if workflow.get("status") == "blocked":
            return {
                "ok": False,
                "error": "Workflow is blocked after a rejected/revoked approval. Create a new workflow.",
                "workflow_id": workflow_id,
            }
        if workflow.get("status") == "waiting_approval":
            approved = self.storage.list_approvals(workflow_id=workflow_id, status="approved")
            if not approved:
                return {"ok": False, "error": "Workflow is waiting for approval.", "workflow_id": workflow_id}
        return self.start_execution(workflow_id, actor=actor, resume=True)

    # ---------------------------------------------------------------- rollback

    def rollback_workflow(self, workflow_id: str, actor: str = "user", reason: str = "") -> Dict[str, Any]:
        workflow = self.storage.get_workflow(workflow_id)
        if workflow is None:
            return {"ok": False, "error": "Workflow not found.", "workflow_id": workflow_id}
        rolled_back: List[str] = []
        failures: List[Dict[str, str]] = []
        for change in reversed(self.storage.list_changes(workflow_id)):
            if change["status"] != "applied":
                continue
            full = self.storage.get_change(change["change_id"], include_content=True)
            if full is None:
                failures.append({"change_id": change["change_id"], "error": "Change record missing."})
                continue
            if self._rollback_change(full, actor, reason or "Rollback requested by user."):
                rolled_back.append(change["change_id"])
            else:
                failures.append({"change_id": change["change_id"], "error": change.get("error") or "Rollback failed."})
        self._emit(
            workflow_id, "workflow.rolled_back",
            {"actor": actor, "rolled_back": rolled_back, "failures": failures},
            level="warning",
        )
        return {
            "ok": not failures,
            "workflow_id": workflow_id,
            "rolled_back": rolled_back,
            "failures": failures,
            "message": f"Rolled back {len(rolled_back)} applied change(s)."
            + ("" if not failures else f" {len(failures)} failure(s)."),
        }

    def _rollback_change(self, change: Dict[str, Any], actor: str, reason: str) -> bool:
        change_id = change["change_id"]
        operation = change["operation"]
        try:
            if operation == "delete":
                manifest_path = self.storage.trash_dir / "_manifests" / f"{change_id}.json" \
                    if self.storage.trash_dir else None
                if manifest_path and manifest_path.exists() and self.safety.restore_from_manifest(manifest_path):
                    pass
                else:
                    path = self.safety.resolve_project_path(change["path"], must_exist=False)
                    original = change.get("original_content") or ""
                    self.safety.write_atomic(path, original)
            elif operation == "modify":
                backup = change.get("backup_path")
                if backup and Path(backup).exists():
                    # Restore the exact backed-up bytes (including newline style).
                    shutil.copy2(Path(backup), self.safety.resolve_project_path(change["path"], must_exist=False))
                else:
                    self.safety.write_atomic(
                        self.safety.resolve_project_path(change["path"], must_exist=False),
                        change.get("original_content") or "",
                    )
            elif operation == "create":
                path = self.safety.resolve_project_path(change["path"], must_exist=False)
                if path.exists():
                    current = _sha256_file(path)
                    if change.get("proposed_sha256") and current != change["proposed_sha256"]:
                        raise SafetyError("Created file changed since rollout; refusing automatic deletion.")
                    path.unlink()
            else:
                raise SafetyError(f"Unsupported operation '{operation}' for rollback.")
            self.storage.update_change(
                change_id,
                status="rolled_back",
                rolled_back_at=utc_now_iso(),
                rollback_available=0,
                error="",
            )
            self._emit(
                change["workflow_id"], "change.rolled_back",
                {"change_id": change_id, "path": change["path"], "operation": operation,
                 "actor": actor, "reason": reason},
                level="warning",
                step_id=change.get("step_id"),
            )
            return True
        except Exception as exc:
            self.storage.update_change(change_id, error=f"Rollback failed: {type(exc).__name__}: {exc}")
            self._emit(
                change["workflow_id"], "change.rollback_failed",
                {"change_id": change_id, "error": str(exc)}, level="error",
                step_id=change.get("step_id"),
            )
            return False

    # ---------------------------------------------------------------- queries

    def get_workflow(self, workflow_id: str) -> Optional[Dict[str, Any]]:
        workflow = self.storage.get_workflow(workflow_id)
        if workflow is None:
            return None
        workflow["ok"] = True
        workflow["events"] = list(reversed(workflow.get("events") or []))
        workflow["executions"] = list(reversed(workflow.get("executions") or []))
        workflow["safety"] = {
            "approval_required_for_write": self.config.approval_required_for_write,
            "require_approval_for_delete": self.config.require_approval_for_delete,
            "require_approval_for_command": self.config.require_approval_for_command,
            "deny_system_changes": self.config.deny_system_changes,
            "backup_before_modification": True,
            "delete_to_trash": True,
            "downloaded_code_execution": False,
        }
        return workflow

    def list_workflows(self, limit: int = 50, status: Optional[str] = None) -> List[Dict[str, Any]]:
        items = self.storage.list_workflows(limit=limit, status=status)
        for item in items:
            item["ok"] = True
        return items

    def list_approvals(self, status: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        return self.storage.list_approvals(status=status, limit=limit)

    def status(self) -> Dict[str, Any]:
        active = []
        with self._lock:
            for workflow_id, thread in list(self._execution_threads.items()):
                if thread.is_alive():
                    active.append(workflow_id)
        return {
            "ok": True,
            "phase": "13",
            "name": "DARCK Ghost Agent",
            "description": (
                "Supervised digital agent: intent interpretation, step decomposition, workflows, "
                "safe file/document/web analysis, approval-gated changes, backups, rollback, stop/revoke."
            ),
            "operational": True,
            "active_executions": active,
            "stats": self.storage.stats(),
            "config": self.config.to_public_dict(),
            "capabilities": [
                "task_interpretation",
                "step_decomposition",
                "workflow_execution",
                "file_read_analysis",
                "web_research",
                "document_processing",
                "change_preparation",
                "approval_gates",
                "backup_rollback",
                "error_resume",
                "stop_revoke",
            ],
            "safety": {
                "writes_require_approval": self.config.approval_required_for_write,
                "deletions_require_approval": self.config.require_approval_for_delete,
                "commands_require_approval": self.config.require_approval_for_command,
                "system_changes_denied": self.config.deny_system_changes,
                "downloaded_code_execution": False,
                "backup_before_every_modification": True,
                "delete_to_reversible_trash": True,
            },
            "allowed_commands": list(self.config.allowed_commands),
        }

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _change_summary(change: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "change_id": change.get("change_id"),
            "path": change.get("path"),
            "operation": change.get("operation"),
            "status": change.get("status"),
        }


def _sha256_file(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()