"""
DARCK NEURAL CORE — Dark Evolution Self-Source Analyzers (Phase 10)
Read-only analysis of the project's own source code:
- identifies possible bugs (syntax errors, bare/silent exceptions, mutable defaults, unsafe calls, unclosed files)
- detects performance problems (nested loops, quadratic string concatenation, linear membership scans, unused imports, high complexity)
- suggests architectural improvements (large modules, high complexity, missing docstrings, packages without tests)

Pure AST/regex/static inspection only: NOTHING is executed here and NO file is modified.
"""

from __future__ import annotations

import ast
import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from code_intelligence.analyzers import analyze_content, detect_language
from .models import DarkEvolutionConfig

CATEGORY_ORDER = {"bug": 0, "performance": 1, "architecture": 2}
SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}

# Map of Code Intelligence static issue codes that are relevant to Dark Evolution.
# Values: (category, severity, default_auto_patchable)
_CODE_INTEL_MAP: Dict[str, Tuple[str, str, bool]] = {
    "PY_SYNTAX_ERROR": ("bug", "error", False),
    "PY_DYNAMIC_EXEC": ("bug", "error", False),
    "PY_UNSAFE_DESERIALIZE": ("bug", "error", False),
    "PY_SUBPROCESS_SHELL": ("bug", "error", False),
    "PY_BARE_EXCEPT": ("bug", "warning", True),
    "PY_MUTABLE_DEFAULT": ("bug", "warning", False),
    "PY_WILDCARD_IMPORT": ("bug", "warning", False),
    "HTML_PARSE_ERROR": ("bug", "error", False),
    "HTML_DUPLICATE_ID": ("bug", "warning", False),
    "HTML_UNCLOSED_TAG": ("bug", "warning", False),
    "HTML_STRAY_CLOSE": ("bug", "warning", False),
    "CSS_UNCLOSED_COMMENT": ("bug", "error", False),
    "CSS_UNBALANCED_BRACES": ("bug", "error", False),
    "JS_UNBALANCED_DELIMITER": ("bug", "error", False),
    "JSON_SYNTAX_ERROR": ("bug", "error", False),
    "JSON_DUPLICATE_KEY": ("bug", "warning", False),
}


@dataclass
class FindingDraft:
    """Single self-analysis finding before it is persisted."""

    category: str
    code: str
    severity: str
    file_path: str
    line: int
    message: str
    explanation: str
    suggestion: str
    auto_patchable: bool = False
    patch_kind: str = ""
    evidence: Dict[str, Any] = field(default_factory=dict)

    def fingerprint(self) -> str:
        """Stable identifier for this finding inside a scan."""
        symbol = str(self.evidence.get("symbol") or self.evidence.get("name") or "")
        names = ",".join(self.evidence.get("names") or [])
        column = str(self.evidence.get("column", ""))
        raw = "|".join([self.code, self.file_path, str(self.line), column, symbol, names])
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "fingerprint": self.fingerprint(),
            "category": self.category,
            "code": self.code,
            "severity": self.severity,
            "file_path": self.file_path,
            "line": self.line,
            "message": self.message,
            "explanation": self.explanation,
            "suggestion": self.suggestion,
            "auto_patchable": bool(self.auto_patchable),
            "patch_kind": self.patch_kind,
            "evidence": self.evidence,
        }


def _looks_like_string(value: ast.AST) -> bool:
    if isinstance(value, ast.JoinedStr):
        return True
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return True
    if isinstance(value, ast.BinOp) and isinstance(value.op, (ast.Add, ast.Mod)):
        return _looks_like_string(value.left) or _looks_like_string(value.right)
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr == "format":
        return True
    return False


def _python_findings(
    rel_path: str,
    content: str,
    protected: bool,
    is_test_file: bool,
) -> List[FindingDraft]:
    """Run Dark Evolution's own Python AST heuristics (read-only)."""
    try:
        tree = ast.parse(content, filename=rel_path)
    except SyntaxError:
        return []  # Code Intelligence already reports PY_SYNTAX_ERROR

    lines = content.splitlines()
    findings: List[FindingDraft] = []

    def add(
        code: str,
        category: str,
        severity: str,
        line: int,
        message: str,
        explanation: str,
        suggestion: str,
        auto_patchable: bool = False,
        patch_kind: str = "",
        evidence: Optional[Dict[str, Any]] = None,
        column: int = 1,
    ) -> None:
        ev = dict(evidence or {})
        ev.setdefault("line", line)
        ev.setdefault("column", column)
        findings.append(
            FindingDraft(
                category=category,
                code=code,
                severity=severity,
                file_path=rel_path,
                line=int(line or 0),
                message=message,
                explanation=explanation,
                suggestion=suggestion,
                auto_patchable=auto_patchable,
                patch_kind=patch_kind,
                evidence=ev,
            )
        )

    # ---------- Parent map & used-name collection ----------
    parents: Dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent

    used_names: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used_names.add(node.id)
        elif isinstance(node, ast.Attribute):
            root = node.value
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name):
                used_names.add(root.id)

    # ---------- Unused top-level imports (auto-patchable) ----------
    if Path(rel_path).name != "__init__.py":
        for node in tree.body:
            if isinstance(node, ast.Import):
                local_names = [a.asname or a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0 or (node.module or "") == "__future__":
                    continue
                if any(a.name == "*" for a in node.names):
                    continue
                local_names = [a.asname or a.name for a in node.names]
            else:
                continue
            if local_names and all(name not in used_names for name in local_names):
                end_line = getattr(node, "end_lineno", node.lineno) or node.lineno
                statement = "\n".join(lines[node.lineno - 1:end_line])
                add(
                    "PERF_UNUSED_IMPORT",
                    "performance",
                    "info",
                    node.lineno,
                    f"Unused import statement ({', '.join(local_names)}).",
                    "Importing unused modules adds startup cost and obscures the module's real dependencies.",
                    "Remove the unused import statement.",
                    auto_patchable=True,
                    patch_kind="remove_unused_import",
                    evidence={
                        "line": node.lineno,
                        "end_line": end_line,
                        "names": local_names,
                        "statement": statement,
                    },
                    column=node.col_offset + 1,
                )

    # ---------- Missing docstrings on public top-level symbols (auto-patchable) ----------
    if not is_test_file:
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if node.name.startswith("_") or ast.get_docstring(node):
                continue
            body_line = node.body[0].lineno if node.body else node.lineno
            can_patch = bool(node.body) and body_line > node.lineno
            kind = "class" if isinstance(node, ast.ClassDef) else "function"
            add(
                "ARCH_MISSING_DOCSTRING",
                "architecture",
                "info",
                node.lineno,
                f"Public {kind} '{node.name}' has no docstring.",
                "Docstrings are the primary API documentation and are surfaced by Code Intelligence's generated docs.",
                f"Add a concise docstring to '{node.name}' describing its purpose, inputs and side effects.",
                auto_patchable=can_patch,
                patch_kind="add_docstring" if can_patch else "",
                evidence={
                    "kind": kind,
                    "name": node.name,
                    "symbol": node.name,
                    "line": node.lineno,
                    "body_line": body_line,
                },
                column=node.col_offset + 1,
            )

    # ---------- AST visitor: exceptions, file handles, loops, complexity hotspots ----------
    def visit(node: ast.AST, loop_depth: int) -> None:
        if isinstance(node, ast.ExceptHandler):
            if node.body and all(isinstance(stmt, (ast.Pass, ast.Continue)) for stmt in node.body):
                add(
                    "BUG_SILENT_EXCEPTION",
                    "bug",
                    "warning",
                    node.lineno,
                    "Exception handler silently swallows errors (pass/continue only).",
                    "Swallowing exceptions hides failures and makes bugs nearly impossible to diagnose.",
                    "Log the exception or handle it explicitly instead of silently ignoring it.",
                    column=node.col_offset + 1,
                )

        if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            new_depth = loop_depth + 1
            if new_depth == 3:
                add(
                    "PERF_NESTED_LOOPS",
                    "performance",
                    "warning",
                    node.lineno,
                    "Three or more levels of nested loops detected.",
                    "Deeply nested loops multiply work as input grows (O(n^3) or worse) and can stall the engine on large data.",
                    "Pre-index lookups with dicts/sets, hoist loop-invariant work, or extract the inner loop into a helper.",
                    column=node.col_offset + 1,
                )
            for child in ast.iter_child_nodes(node):
                visit(child, new_depth)
            return

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for child in ast.iter_child_nodes(node):
                visit(child, 0)
            return

        if (
            loop_depth > 0
            and isinstance(node, ast.AugAssign)
            and isinstance(node.op, ast.Add)
            and isinstance(node.target, ast.Name)
            and _looks_like_string(node.value)
        ):
            add(
                "PERF_STRING_CONCAT_IN_LOOP",
                "performance",
                "warning",
                node.lineno,
                f"String built with '+=' inside a loop on '{node.target.id}'.",
                "Repeated string concatenation inside a loop copies the accumulated string on every iteration, which is O(n^2).",
                "Append fragments to a list and join them once with ''.join(parts) after the loop.",
                column=node.col_offset + 1,
            )

        if isinstance(node, ast.Compare):
            for op, comp in zip(node.ops, node.comparators):
                if isinstance(op, (ast.In, ast.NotIn)) and isinstance(comp, (ast.List, ast.Tuple)) and len(comp.elts) >= 3:
                    add(
                        "PERF_LIST_MEMBERSHIP",
                        "performance",
                        "warning",
                        node.lineno,
                        f"Membership test against a {len(comp.elts)}-element sequence literal.",
                        "Membership checks on a list or tuple perform a linear scan on every evaluation.",
                        "Use a set or frozenset literal for O(1) membership lookups.",
                        column=getattr(comp, "col_offset", node.col_offset) + 1,
                    )

        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
            parent = parents.get(node)
            enclosed = False
            while parent is not None:
                if isinstance(parent, ast.withitem):
                    enclosed = True
                    break
                parent = parents.get(parent)
            if not enclosed:
                add(
                    "BUG_FILE_OPEN_WITHOUT_WITH",
                    "bug",
                    "warning",
                    node.lineno,
                    "open() call is not used inside a 'with' statement.",
                    "A file opened without a context manager may leak its handle if an exception occurs before close().",
                    "Use 'with open(...) as f:' so the file is always closed.",
                    column=node.col_offset + 1,
                )

        for child in ast.iter_child_nodes(node):
            visit(child, loop_depth)

    visit(tree, 0)
    return findings


def _missing_test_findings(base_dir: Path, ignored_dirs: Set[str]) -> List[FindingDraft]:
    """Suggest tests for top-level packages that no test file imports."""
    tests_dir = base_dir / "tests"
    combined = ""
    if tests_dir.is_dir():
        chunks: List[str] = []
        for p in sorted(tests_dir.glob("test_*.py")):
            try:
                chunks.append(p.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
        combined = "\n".join(chunks)

    findings: List[FindingDraft] = []
    skip = {"tests", "static", "templates"}
    for child in sorted(base_dir.iterdir()):
        if not child.is_dir() or child.name in ignored_dirs or child.name in skip:
            continue
        if not (child / "__init__.py").exists():
            continue
        if re.search(rf"\b(?:from|import)\s+{re.escape(child.name)}\b", combined):
            continue
        findings.append(
            FindingDraft(
                category="architecture",
                code="ARCH_MISSING_TESTS",
                severity="warning",
                file_path=f"{child.name}/__init__.py",
                line=1,
                message=f"No automated tests reference package '{child.name}'.",
                explanation=(
                    f"The package '{child.name}' is not imported by any tests/test_*.py file, "
                    "so regressions in it would go undetected by the test suite."
                ),
                suggestion=f"Add unit tests under tests/ that import and exercise '{child.name}'.",
                auto_patchable=False,
                evidence={"line": 1, "column": 1, "package": child.name},
            )
        )
    return findings


def analyze_project(
    base_dir: Path | str,
    config: DarkEvolutionConfig,
    is_protected_fn,
) -> Dict[str, Any]:
    """
    Analyze the whole project read-only and return findings + summary.

    ``is_protected_fn(rel_path) -> (bool, pattern)`` marks security/config/governance
    files whose findings are reported but never auto-patchable.
    """
    base = Path(base_dir).resolve()
    ignored = set(config.ignored_dirs)
    ext_set = set(config.supported_extensions)
    files: List[Path] = []
    for root, dirs, filenames in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in ignored)
        for fname in sorted(filenames):
            p = Path(root) / fname
            if p.suffix.lower() in ext_set:
                files.append(p)
                if len(files) >= config.max_scan_files:
                    break
        if len(files) >= config.max_scan_files:
            break

    findings: List[FindingDraft] = []
    errors: List[Dict[str, str]] = []
    by_language: Dict[str, int] = {}
    total_lines = 0
    total_bytes = 0
    files_scanned = 0
    skipped_large: List[str] = []

    for p in files:
        try:
            rel = p.resolve().relative_to(base).as_posix()
        except ValueError:
            continue
        try:
            size = p.stat().st_size
        except OSError as exc:
            errors.append({"file": rel, "error": str(exc)})
            continue
        if size > config.max_file_bytes:
            skipped_large.append(rel)
            continue
        try:
            content = p.read_text(encoding="utf-8", errors="replace")
            lang = detect_language(p.name)
            analysis = analyze_content(content, rel, language=lang)
        except (OSError, ValueError) as exc:
            errors.append({"file": rel, "error": str(exc)})
            continue

        data = analysis.to_dict()
        files_scanned += 1
        total_lines += int(data["line_count"])
        total_bytes += size
        by_language[lang] = by_language.get(lang, 0) + 1

        protected, _pattern = is_protected_fn(rel)
        is_test = rel.startswith("tests/")
        per_file: List[FindingDraft] = []

        for issue in analysis.issues:
            spec = _CODE_INTEL_MAP.get(issue.code)
            if spec is None:
                continue
            category, severity, _default_auto = spec
            patch_kind = ""
            auto_patchable = False
            if issue.code == "PY_BARE_EXCEPT" and lang == "python":
                patch_kind = "replace_bare_except"
                auto_patchable = True
            per_file.append(
                FindingDraft(
                    category=category,
                    code=issue.code,
                    severity=severity,
                    file_path=rel,
                    line=int(issue.line or 0),
                    message=issue.message,
                    explanation=issue.explanation,
                    suggestion=issue.suggestion,
                    auto_patchable=auto_patchable,
                    patch_kind=patch_kind,
                    evidence={"line": issue.line, "column": issue.column},
                )
            )

        if lang == "python":
            per_file.extend(_python_findings(rel, content, protected, is_test))
            line_count = int(data["line_count"])
            if line_count > config.large_module_lines:
                per_file.append(
                    FindingDraft(
                        category="architecture",
                        code="ARCH_LARGE_MODULE",
                        severity="info",
                        file_path=rel,
                        line=1,
                        message=f"Large module: {line_count} lines (threshold {config.large_module_lines}).",
                        explanation=(
                            "Very large modules concentrate many responsibilities, making review, testing and "
                            "safe modification harder."
                        ),
                        suggestion="Split cohesive responsibilities into smaller modules or helpers.",
                        evidence={"line": 1, "column": 1, "lines": line_count},
                    )
                )
            complexity = int(data["complexity_score"])
            if complexity > config.high_complexity_threshold:
                per_file.append(
                    FindingDraft(
                        category="architecture",
                        code="ARCH_HIGH_COMPLEXITY",
                        severity="warning",
                        file_path=rel,
                        line=1,
                        message=f"High cyclomatic complexity ({complexity}).",
                        explanation=(
                            f"The module's decision-path count is {complexity} (threshold {config.high_complexity_threshold}), "
                            "which increases regression risk when changing it."
                        ),
                        suggestion="Extract small focused functions and replace deep branching with dispatch tables.",
                        evidence={"line": 1, "column": 1, "complexity": complexity},
                    )
                )

        for f in per_file:
            if protected:
                f.auto_patchable = False
                f.evidence["protected"] = True
                f.evidence["protection_reason"] = (
                    "Protected path (security/config/governance): automatic patch generation is disabled."
                )
            findings.append(f)

    for f in _missing_test_findings(base, ignored):
        protected, _pat = is_protected_fn(f.file_path)
        if protected:
            f.auto_patchable = False
            f.evidence["protected"] = True
        findings.append(f)

    # Deduplicate by fingerprint while keeping sorted deterministic order
    dedup: Dict[str, FindingDraft] = {}
    for f in findings:
        dedup.setdefault(f.fingerprint(), f)
    ordered = sorted(
        dedup.values(),
        key=lambda f: (
            CATEGORY_ORDER.get(f.category, 9),
            SEVERITY_ORDER.get(f.severity, 9),
            f.file_path,
            f.line,
            f.code,
        ),
    )
    if len(ordered) > config.max_findings_per_scan:
        ordered = ordered[: config.max_findings_per_scan]

    by_category = {"bug": 0, "performance": 0, "architecture": 0}
    by_severity = {"error": 0, "warning": 0, "info": 0}
    auto_patchable_count = 0
    protected_count = 0
    for f in ordered:
        if f.category in by_category:
            by_category[f.category] += 1
        if f.severity in by_severity:
            by_severity[f.severity] += 1
        if f.auto_patchable:
            auto_patchable_count += 1
        if f.evidence.get("protected"):
            protected_count += 1

    summary = {
        "files_scanned": files_scanned,
        "total_lines": total_lines,
        "total_bytes": total_bytes,
        "by_language": by_language,
        "findings_total": len(ordered),
        "by_category": by_category,
        "by_severity": by_severity,
        "auto_patchable": auto_patchable_count,
        "protected_findings": protected_count,
        "skipped_large_files": skipped_large,
        "errors": errors,
    }
    return {"ok": True, "findings": [f.to_dict() for f in ordered], "summary": summary}
