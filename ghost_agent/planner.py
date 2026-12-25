"""
DARCK NEURAL CORE — Ghost Agent Planner (Phase 13)

Deterministic intent classification and dependency-ordered workflow construction.
The planner is intentionally heuristic and transparent: it never claims to understand
more than the request signals, and it emits explicit step metadata so the UI and
audits can show why each action was chosen.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .models import (
    PlanStep,
    TaskClassification,
    Workflow,
    utc_now_iso,
)

CODE_EXTENSIONS = {
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".html",
    ".htm",
    ".css",
    ".json",
}

DOCUMENT_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".doc",
    ".txt",
    ".md",
    ".markdown",
    ".csv",
    ".json",
    ".html",
    ".htm",
}

EDIT_OPERATIONS = {"create", "modify", "update", "delete", "remove"}

HUNGARIAN_EDIT_WORDS = (
    "módosít",
    "modifik",
    "szerkess",
    "hozz létre",
    "hozzalétre",
    "javít",
    "javits",
    "refaktor",
    "implementál",
    "implemental",
    "töröl",
    "törles",
    "újrakészít",
    "new file",
    "create a",
    "create an",
    "modify",
    "edit the",
    "update the",
    "fix the",
    "fix ",
    "refactor",
    "implement",
    "rewrite",
    "delete the",
    "remove the",
    "add a function",
    "add a method",
)

CODE_HINT_WORDS = (
    "code",
    "file",
    "function",
    "class",
    "module",
    "bug",
    "error",
    "test",
    "tests",
    "refactor",
    "python",
    "javascript",
    "typescript",
    "html",
    "css",
    "json",
    "engine",
    "parser",
    "api",
)

RESEARCH_WORDS = (
    "research",
    "search",
    "find",
    "latest",
    "news",
    "compare",
    "overview",
    "information",
    "sources",
    "kutatás",
    "keres",
    "talál",
    "talál",
    "legfrissebb",
    "hírek",
    "hírek",
    "összehasonlít",
    "összehasonlitas",
    "tudás",
)

DOCUMENT_WORDS = (
    "document",
    "documents",
    "pdf",
    "docx",
    "file",
    "summar",
    "summary",
    "extract",
    "analyze",
    "analyse",
    "elemz",
    "összefoglal",
    "osszegfoglal",
    "dokumentum",
    "tartalom",
)

ANALYSIS_WORDS = (
    "analyze",
    "analyse",
    "review",
    "audit",
    "inspect",
    "explain",
    "summar",
    "security",
    "vulnerability",
    "bug",
    "test",
    "recommend",
    "elemz",
    "ellenőrz",
    "ellenorzo",
    "vizsga",
    "biztons",
    "hib",
    "teszt",
    "javasolt",
)

GENERIC_REPLY_HINTS = (
    "hello",
    "help",
    "status",
    "what can",
    "hogyan segí",
    "miben segít",
)


class GhostPlanner:
    """Builds transparent, dependency-ordered Ghost workflows."""

    def __init__(self, config: Any) -> None:
        self.config = config

    # ------------------------------------------------------------ classification

    def classify(
        self,
        request: str,
        files: Optional[List[str]] = None,
        query: Optional[str] = None,
        document_path: Optional[str] = None,
        edits: Optional[List[Dict[str, Any]]] = None,
        run_tests: bool = False,
    ) -> TaskClassification:
        files = [str(f) for f in (files or []) if str(f).strip()]
        edits = list(edits or [])
        query = (query or "").strip()
        document_path = (document_path or "").strip() or None
        text = request.lower()
        language = "hu" if self._looks_hungarian(request) else "en"

        has_files = bool(files)
        has_query = bool(query)
        has_document = bool(document_path)
        has_edits = bool(edits)
        has_code = any(self._is_code_path(f) for f in files) or any(
            self._looks_like_code_edit(edit) for edit in edits
        )

        edit_signal = any(word in text for word in HUNGARIAN_EDIT_WORDS)
        analysis_signal = any(word in text for word in ANALYSIS_WORDS)
        research_signal = any(word in text for word in RESEARCH_WORDS)
        document_signal = any(word in text for word in DOCUMENT_WORDS)

        if has_edits:
            if has_document and (has_files or has_query):
                intent = "mixed_task"
            elif has_code or any(word in text for word in CODE_HINT_WORDS):
                intent = "code_change"
            else:
                intent = "file_change"
        elif has_document and has_files:
            intent = "document_analysis"
        elif has_document:
            intent = "document_analysis"
        elif has_query and has_files:
            intent = "research"
        elif has_query:
            intent = "research"
        elif has_files and (edit_signal or analysis_signal or has_code):
            intent = "code_analysis" if not edit_signal else "code_change"
        elif has_files:
            intent = "file_review"
        elif has_query and research_signal:
            intent = "research"
        elif has_document and document_signal:
            intent = "document_analysis"
        else:
            intent = "general_task"

        if intent in ("code_change", "file_change", "mixed_task") and has_edits:
            requires_changes = True
        else:
            requires_changes = False

        capabilities = ["planning", "reporting"]
        if has_files:
            capabilities.append("file_read")
        if has_code or intent in ("code_analysis", "code_change"):
            capabilities.append("code_analysis")
        if has_query:
            capabilities.append("web_research")
        if has_document:
            capabilities.append("document_processing")
        if has_edits:
            capabilities.extend(["file_write", "backup_and_rollback"])
        if run_tests:
            capabilities.append("command_execution")

        score = 1 if (has_files or has_query or has_document) else 0
        score += min(len(files), 3)
        score += len(edits)
        if has_query:
            score += 2
        if has_document:
            score += 2
        if run_tests:
            score += 2
        if len(request.split()) > 60:
            score += 2

        if score >= 5 or (
            intent in ("code_change", "mixed_task")
            and (len(files) > 1 or len(edits) > 1 or run_tests)
        ):
            complexity = "complex"
        elif score >= 2 or len(request.split()) > 35:
            complexity = "moderate"
        else:
            complexity = "simple"

        confidence = 0.55
        if has_files:
            confidence += 0.1
        if has_query:
            confidence += 0.1
        if has_document:
            confidence += 0.1
        if has_edits:
            confidence += 0.15
        if edit_signal or analysis_signal or research_signal:
            confidence += 0.1
        confidence = min(0.97, round(confidence, 2))

        if intent in ("code_change", "file_change", "mixed_task"):
            risk = "high" if has_edits else "medium"
        elif intent in ("research", "document_analysis"):
            risk = "low"
        else:
            risk = "low"

        summary = self._summary(intent, has_files, has_query, has_document, has_edits, run_tests)

        return TaskClassification(
            intent=intent,
            complexity=complexity,
            language=language,
            confidence=confidence,
            summary=summary,
            capabilities=list(dict.fromkeys(capabilities)),
            risk_level=risk,
            requires_changes=requires_changes,
            requires_web=has_query,
            requires_documents=has_document,
            requires_tests=bool(run_tests and has_edits),
            sources=[
                name
                for name, enabled in (
                    ("files", has_files),
                    ("web", has_query),
                    ("documents", has_document),
                    ("edits", has_edits),
                )
                if enabled
            ],
        )

    def _summary(
        self,
        intent: str,
        has_files: bool,
        has_query: bool,
        has_document: bool,
        has_edits: bool,
        run_tests: bool,
    ) -> str:
        parts = []
        if has_files:
            parts.append("project files")
        if has_query:
            parts.append("public web research")
        if has_document:
            parts.append("document processing")
        if has_edits:
            parts.append("file changes")
        if run_tests:
            parts.append("restricted verification")
        if not parts:
            return "Supervised local task with no external sources supplied."
        return "Plan covers " + " + ".join(parts) + "."

    # ------------------------------------------------------------------- planning

    def build_workflow(
        self,
        workflow_id: str,
        request: str,
        classification: TaskClassification,
        files: Optional[List[str]] = None,
        query: Optional[str] = None,
        document_path: Optional[str] = None,
        document_name: Optional[str] = None,
        edits: Optional[List[Dict[str, Any]]] = None,
        run_tests: bool = False,
        actor: str = "user",
        options: Optional[Dict[str, Any]] = None,
    ) -> Workflow:
        files = [str(f) for f in (files or []) if str(f).strip()]
        if document_path:
            files = [f for f in files if f != document_path]
        edits = list(edits or [])
        query = (query or "").strip() or None
        document_path = (document_path or "").strip() or None
        options = dict(options or {})
        options.setdefault("run_tests", bool(run_tests))
        options.setdefault("edits_count", len(edits))
        options.setdefault("files_count", len(files))

        steps: List[PlanStep] = []
        gather_deps: List[str] = []

        steps.append(
            PlanStep(
                step_id="understand",
                action="analyze_request",
                title="Interpret request",
                description=(
                    "Classify intent, complexity, risk and required capabilities; define the "
                    "supervised execution boundary."
                ),
                params={
                    "request": request,
                    "files": files[: self.config.max_files_per_task],
                    "query": query,
                    "document_path": document_path,
                    "edits_count": len(edits),
                    "run_tests": bool(run_tests),
                },
                requires_approval=False,
                risk_level="low",
            )
        )

        if files:
            steps.append(
                PlanStep(
                    step_id="read_files",
                    action="read_files",
                    title="Read project files",
                    description=(
                        "Safely read the requested files inside the project root, with size, "
                        "path and sensitive-file guards."
                    ),
                    dependencies=["understand"],
                    params={
                        "files": files[: self.config.max_files_per_task],
                        "max_file_bytes": self.config.max_file_bytes,
                        "max_total_read_chars": self.config.max_total_read_chars,
                        "include_content": True,
                    },
                    requires_approval=False,
                    risk_level="low",
                )
            )
            gather_deps.append("read_files")

            if any(self._is_code_path(f) for f in files):
                steps.append(
                    PlanStep(
                        step_id="analyze_files",
                        action="analyze_files",
                        title="Analyze code",
                        description=(
                            "Run static, non-executing analysis on code files for syntax, "
                            "issues, complexity and dependencies."
                        ),
                        dependencies=["read_files"],
                        params={"files": files},
                        requires_approval=False,
                        risk_level="low",
                    )
                )
                gather_deps.append("analyze_files")

        if document_path:
            steps.append(
                PlanStep(
                    step_id="process_document",
                    action="process_document",
                    title="Process document",
                    description=(
                        "Extract and analyze the document through Deep Reader and index the "
                        "result in Knowledge Vault."
                    ),
                    dependencies=["understand"],
                    params={
                        "path": document_path,
                        "filename": document_name or document_path,
                        "max_bytes": self.config.max_file_bytes,
                    },
                    requires_approval=False,
                    risk_level="low",
                )
            )
            gather_deps.append("process_document")

        if query:
            steps.append(
                PlanStep(
                    step_id="web_research",
                    action="web_research",
                    title="Web research",
                    description=(
                        "Run a bounded public-source search through Web Hunter with robots, "
                        "URL and domain protections. Results are data only."
                    ),
                    dependencies=["understand"],
                    params={
                        "query": query,
                        "max_results": min(self.config.max_web_results, 25),
                    },
                    requires_approval=False,
                    risk_level="medium",
                )
            )
            gather_deps.append("web_research")

        if not gather_deps:
            steps.append(
                PlanStep(
                    step_id="project_scan",
                    action="list_files",
                    title="Scan project",
                    description="Collect a bounded project structure when no explicit source was supplied.",
                    dependencies=["understand"],
                    params={"path": ".", "max_files": 300},
                    requires_approval=False,
                    risk_level="low",
                )
            )
            gather_deps.append("project_scan")

        if edits:
            steps.append(
                PlanStep(
                    step_id="propose_changes",
                    action="propose_changes",
                    title="Prepare changes & request approval",
                    description=(
                        "Create backups or trash journals, compute diffs and static validation, "
                        "then pause for explicit approval before any write."
                    ),
                    dependencies=list(gather_deps),
                    params={
                        "edits": edits,
                        "rationale": request[:1000],
                        "max_file_bytes": self.config.max_file_bytes,
                    },
                    requires_approval=False,
                    risk_level="high",
                )
            )
            apply_step = PlanStep(
                step_id="apply_changes",
                action="apply_changes",
                title="Apply approved changes",
                description=(
                    "Re-check hashes and apply the approved batch atomically. Deletions move "
                    "files to the reversible trash journal."
                ),
                dependencies=["propose_changes"],
                params={"approval_from_step": "propose_changes"},
                requires_approval=self.config.approval_required_for_write,
                risk_level="high",
            )
            steps.append(apply_step)
            gather_deps.append("apply_changes")

            if run_tests:
                steps.append(
                    PlanStep(
                        step_id="run_command",
                        action="run_command",
                        title="Run restricted verification",
                        description=(
                            "Execute an allowlisted test/compile command only after a separate "
                            "approval. Downloaded code is never executed."
                        ),
                        dependencies=["apply_changes"],
                        params={
                            "command": ["unittest", "discover", "-s", "tests"],
                            "purpose": "verify applied changes",
                        },
                        requires_approval=self.config.require_approval_for_command,
                        risk_level="high",
                    )
                )
                gather_deps.append("run_command")
        else:
            # Pure analysis/reporting tasks remain read-only.
            pass

        synth_deps = list(gather_deps)
        steps.append(
            PlanStep(
                step_id="synthesize",
                action="synthesize",
                title="Synthesize findings",
                description=(
                    "Combine file, code, document and web evidence into a concise, "
                    "caveated findings summary."
                ),
                dependencies=synth_deps,
                params={
                    "include_files": bool(files),
                    "include_web": bool(query),
                    "include_document": bool(document_path),
                    "include_changes": bool(edits),
                },
                requires_approval=False,
                risk_level="low",
            )
        )

        steps.append(
            PlanStep(
                step_id="report",
                action="report",
                title="Final report",
                description="Produce the final report and mark the workflow completed.",
                dependencies=["synthesize"],
                params={},
                requires_approval=False,
                risk_level="low",
            )
        )

        if len(steps) > self.config.max_steps:
            # Defensive bound; the planner normally emits well below this.
            steps = steps[: self.config.max_steps]

        return Workflow(
            workflow_id=workflow_id,
            request=request,
            classification=classification,
            steps=steps,
            status="ready",
            actor=actor,
            options=options,
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        )

    # ----------------------------------------------------------------- utilities

    @staticmethod
    def _looks_hungarian(text: str) -> bool:
        lowered = str(text).lower()
        if any(word in lowered for word in (" a ", " az ", " és ", " van ", " vesz ", " kell ")):
            return True
        if any(lowered.endswith(suffix) for suffix in ("lem", "ted", "jük", "óa", "eba")):
            return True
        return False

    @staticmethod
    def _is_code_path(path: str) -> bool:
        from pathlib import Path

        return Path(str(path)).suffix.lower() in CODE_EXTENSIONS

    @staticmethod
    def _looks_like_code_edit(edit: Dict[str, Any]) -> bool:
        path = str(edit.get("path", ""))
        return GhostPlanner._is_code_path(path)