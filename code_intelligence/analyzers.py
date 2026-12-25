"""
DARCK NEURAL CORE — Static Code Analyzers (Phase 08)
Pure read-only analysis for Python, HTML, CSS, JavaScript, and JSON.
NEVER executes untrusted code (uses ast.parse, html.parser, json.loads, and regex/lexer checks).
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .models import (
    EXTENSION_TO_LANGUAGE,
    CodeIssue,
    FileAnalysis,
    SUPPORTED_LANGUAGES,
)

_STDLIB_MODULES: Set[str] = set(getattr(sys, "stdlib_module_names", ()))
_TODO_RE = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b[:\s]*(.*)", re.IGNORECASE)
_JS_DANGEROUS_PATTERNS = (
    ("JS_EVAL", "error", re.compile(r"\beval\s*\("),
     "Use of eval() detected.",
     "eval() executes arbitrary strings as JavaScript, creating severe code-injection and XSS risks.",
     "Replace eval() with JSON.parse() for data or an explicit dispatch map for logic."),
    ("JS_NEW_FUNCTION", "error", re.compile(r"\bnew\s+Function\s*\("),
     "Use of new Function() detected.",
     "Dynamic function construction behaves like eval() and can execute untrusted strings.",
     "Use static functions or structured configuration instead of generating code from strings."),
    ("JS_DOCUMENT_WRITE", "warning", re.compile(r"\bdocument\.write\s*\("),
     "Use of document.write() detected.",
     "document.write() can overwrite the document after load and introduces XSS hazards.",
     "Use DOM APIs such as createElement() and textContent instead."),
    ("JS_INNER_HTML", "warning", re.compile(r"\.innerHTML\s*="),
     "Direct innerHTML assignment detected.",
     "Assigning unescaped strings to innerHTML can introduce cross-site scripting (XSS).",
     "Prefer textContent for plain text or ensure every interpolated value is HTML-escaped."),
    ("JS_VAR", "info", re.compile(r"\bvar\s+[A-Za-z_$]"),
     "Legacy 'var' declaration used.",
     "'var' is function-scoped and hoisted, which frequently causes subtle shadowing bugs.",
     "Use 'const' by default and 'let' when reassignment is needed."),
    ("JS_CONSOLE_LOG", "info", re.compile(r"\bconsole\.log\s*\("),
     "console.log() call present.",
     "Leftover debug logging can clutter browser consoles or expose internal state.",
     "Remove temporary debug logs or gate them behind an explicit debug flag."),
)


def sha256_text(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def detect_language(path_or_name: str, explicit: Optional[str] = None) -> str:
    if explicit:
        norm = explicit.strip().lower()
        if norm in ("py",):
            norm = "python"
        elif norm in ("js", "mjs", "cjs"):
            norm = "javascript"
        elif norm in ("htm",):
            norm = "html"
        if norm not in SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported language '{explicit}'. Supported: {', '.join(SUPPORTED_LANGUAGES)}.")
        return norm
    ext = Path(path_or_name).suffix.lower()
    lang = EXTENSION_TO_LANGUAGE.get(ext)
    if lang is None:
        raise ValueError(f"Unsupported file extension '{ext or 'none'}'.")
    return lang


def _complexity_label(score: int) -> str:
    if score <= 8:
        return "LOW"
    if score <= 20:
        return "MEDIUM"
    return "HIGH"


def _scan_todos(lines: List[str], issues: List[CodeIssue]) -> None:
    for idx, line in enumerate(lines, start=1):
        m = _TODO_RE.search(line)
        if m:
            tag = m.group(1).upper()
            note = m.group(2).strip()[:120]
            issues.append(CodeIssue(
                code=f"MARKER_{tag}",
                severity="info",
                line=idx,
                column=m.start() + 1,
                message=f"{tag} marker found{(': ' + note) if note else '.'}",
                explanation=f"A {tag} comment marks unfinished work, a known caveat, or a workaround.",
                suggestion="Track this item in tests or a task list before shipping changes.",
                category="maintainability",
            ))


def _analyze_python(content: str, file_path: str) -> FileAnalysis:
    lines = content.splitlines()
    issues: List[CodeIssue] = []
    symbols: List[Dict[str, Any]] = []
    dependencies: List[Dict[str, Any]] = []
    suggestions: List[str] = []
    test_recs: List[str] = []
    complexity = 1
    syntax_ok = True

    try:
        tree = ast.parse(content, filename=file_path)
    except SyntaxError as exc:
        syntax_ok = False
        line_no = exc.lineno or 1
        col_no = exc.offset or 1
        issues.append(CodeIssue(
            code="PY_SYNTAX_ERROR",
            severity="error",
            line=line_no,
            column=col_no,
            message=f"SyntaxError: {exc.msg}",
            explanation=(
                f"Python failed to parse line {line_no}, column {col_no}: {exc.msg}. "
                "Syntax errors prevent the module from importing or executing."
            ),
            suggestion="Check brackets, quotes, colons, indentation, and incomplete statements near this line.",
            category="syntax",
        ))
        suggestions.append("Fix the Python syntax error before running static checks or tests.")
        test_recs.append(f"Add a compile check (`python -m py_compile {file_path}`) once syntax is fixed.")
        return FileAnalysis(
            file_path=file_path, language="python", syntax_ok=False,
            line_count=len(lines), size_bytes=len(content.encode("utf-8")),
            sha256=sha256_text(content), complexity_score=0, complexity_label="UNKNOWN",
            symbols=symbols, dependencies=dependencies, issues=issues,
            suggestions=suggestions, test_recommendations=test_recs,
            documentation_md=f"# {file_path}\n\n- Language: `python`\n- Status: **SyntaxError** at line {line_no}: {exc.msg}\n",
        )

    # Track imports and used names for unused-import detection
    imported: Dict[str, Tuple[int, str]] = {}
    used_names: Set[str] = set()
    public_funcs: List[str] = []
    public_classes: List[str] = []
    is_future_import_seen = False

    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.ExceptHandler, ast.With, ast.AsyncWith)):
            complexity += 1
        elif isinstance(node, ast.BoolOp):
            complexity += max(0, len(node.values) - 1)
        elif isinstance(node, ast.IfExp):
            complexity += 1
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used_names.add(node.id)
        elif isinstance(node, ast.Attribute):
            root = node.value
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name):
                used_names.add(root.id)

        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                local_name = alias.asname or top
                kind = "stdlib" if top in _STDLIB_MODULES else "external"
                dependencies.append({"module": alias.name, "kind": kind, "line": node.lineno})
                imported[local_name] = (node.lineno, alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            top = mod.split(".")[0] if mod else ""
            if mod == "__future__":
                is_future_import_seen = True
                continue
            kind = "local" if node.level > 0 else ("stdlib" if top in _STDLIB_MODULES else "external")
            dependencies.append({"module": ("." * node.level) + mod, "kind": kind, "line": node.lineno})
            for alias in node.names:
                if alias.name == "*":
                    issues.append(CodeIssue(
                        code="PY_WILDCARD_IMPORT", severity="warning",
                        line=node.lineno, column=node.col_offset + 1,
                        message=f"Wildcard import from '{mod}'.",
                        explanation="Star imports pollute the namespace and hide where symbols originate.",
                        suggestion="Import only the explicit symbols you need.",
                        category="static",
                    ))
                else:
                    imported[alias.asname or alias.name] = (node.lineno, f"{mod}.{alias.name}" if mod else alias.name)

        elif isinstance(node, ast.ExceptHandler) and node.type is None:
            issues.append(CodeIssue(
                code="PY_BARE_EXCEPT", severity="warning",
                line=node.lineno, column=node.col_offset + 1,
                message="Bare 'except:' clause catches BaseException.",
                explanation="Catching everything hides KeyboardInterrupt, SystemExit, and genuine programming bugs.",
                suggestion="Catch specific exception types (e.g., ValueError, OSError) or 'except Exception:'.",
                category="bug_risk",
            ))

        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end_line = getattr(node, "end_lineno", node.lineno) or node.lineno
            fn_len = end_line - node.lineno + 1
            is_public = not node.name.startswith("_")
            symbols.append({
                "kind": "async_function" if isinstance(node, ast.AsyncFunctionDef) else "function",
                "name": node.name,
                "line": node.lineno,
                "end_line": end_line,
                "args": [a.arg for a in node.args.args],
                "has_docstring": bool(ast.get_docstring(node)),
            })
            if is_public:
                public_funcs.append(node.name)
                if not ast.get_docstring(node):
                    issues.append(CodeIssue(
                        code="PY_MISSING_DOCSTRING", severity="info",
                        line=node.lineno, column=node.col_offset + 1,
                        message=f"Public function '{node.name}' lacks a docstring.",
                        explanation="Missing docstrings make APIs harder to understand and maintain.",
                        suggestion=f"Add a concise docstring describing '{node.name}' inputs, return value, and side effects.",
                        category="documentation",
                    ))
            if fn_len > 80:
                issues.append(CodeIssue(
                    code="PY_LONG_FUNCTION", severity="info",
                    line=node.lineno, column=node.col_offset + 1,
                    message=f"Function '{node.name}' spans {fn_len} lines.",
                    explanation="Very long functions are harder to read, reason about, and unit-test.",
                    suggestion=f"Consider splitting '{node.name}' into smaller focused helper functions.",
                    category="maintainability",
                ))
            for default in list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]:
                if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                    issues.append(CodeIssue(
                        code="PY_MUTABLE_DEFAULT", severity="warning",
                        line=node.lineno, column=default.col_offset + 1,
                        message=f"Mutable default argument in '{node.name}'.",
                        explanation="Mutable defaults are shared across every call, causing unexpected state leakage.",
                        suggestion="Use None as the default value and initialize the container inside the function body.",
                        category="bug_risk",
                    ))

        elif isinstance(node, ast.ClassDef):
            is_public = not node.name.startswith("_")
            symbols.append({
                "kind": "class",
                "name": node.name,
                "line": node.lineno,
                "end_line": getattr(node, "end_lineno", node.lineno) or node.lineno,
                "has_docstring": bool(ast.get_docstring(node)),
            })
            if is_public:
                public_classes.append(node.name)
                if not ast.get_docstring(node):
                    issues.append(CodeIssue(
                        code="PY_MISSING_DOCSTRING", severity="info",
                        line=node.lineno, column=node.col_offset + 1,
                        message=f"Public class '{node.name}' lacks a docstring.",
                        explanation="Class docstrings clarify responsibilities and invariants.",
                        suggestion=f"Add a short docstring explaining the role of '{node.name}'.",
                        category="documentation",
                    ))

        elif isinstance(node, ast.Call):
            func_name = ""
            if isinstance(node.func, ast.Name):
                func_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                parent = node.func.value.id if isinstance(node.func.value, ast.Name) else ""
                func_name = f"{parent}.{node.func.attr}" if parent else node.func.attr
            if func_name in ("eval", "exec", "__import__"):
                issues.append(CodeIssue(
                    code="PY_DYNAMIC_EXEC", severity="error",
                    line=node.lineno, column=node.col_offset + 1,
                    message=f"Dangerous dynamic execution call '{func_name}()'.",
                    explanation="Dynamic execution of strings can run arbitrary untrusted code.",
                    suggestion="Replace with ast.literal_eval(), explicit dispatch maps, or static imports.",
                    category="security",
                ))
            elif func_name in ("pickle.loads", "pickle.load", "marshal.loads"):
                issues.append(CodeIssue(
                    code="PY_UNSAFE_DESERIALIZE", severity="error",
                    line=node.lineno, column=node.col_offset + 1,
                    message=f"Unsafe deserialization '{func_name}()'.",
                    explanation="Unpickling untrusted data allows arbitrary code execution.",
                    suggestion="Use JSON or another data-only serialization format.",
                    category="security",
                ))
            elif func_name.startswith("subprocess."):
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        issues.append(CodeIssue(
                            code="PY_SUBPROCESS_SHELL", severity="error",
                            line=node.lineno, column=node.col_offset + 1,
                            message="subprocess call uses shell=True.",
                            explanation="Passing shell=True invites command injection if any argument is derived from input.",
                            suggestion="Pass an explicit argument list with shell=False.",
                            category="security",
                        ))

    # Unused imports (skip __init__.py re-exports)
    if not file_path.replace("\\", "/").endswith("__init__.py") and not is_future_import_seen:
        pass
    if not file_path.replace("\\", "/").endswith("__init__.py"):
        for local_name, (lineno, full_name) in imported.items():
            if local_name not in used_names and local_name not in ("TYPE_CHECKING",):
                issues.append(CodeIssue(
                    code="PY_UNUSED_IMPORT", severity="info",
                    line=lineno, column=1,
                    message=f"Imported symbol '{local_name}' ({full_name}) appears unused.",
                    explanation="Unused imports increase startup cost and obscure real module dependencies.",
                    suggestion=f"Remove '{local_name}' if it is not re-exported or used dynamically.",
                    category="maintainability",
                ))

    _scan_todos(lines, issues)
    issues.sort(key=lambda i: ({"error": 0, "warning": 1, "info": 2}.get(i.severity, 3), i.line))

    if any(i.category == "security" for i in issues):
        suggestions.append("Resolve all security findings (dynamic exec, unsafe deserialization, shell=True) before approval.")
    if any(i.code == "PY_MUTABLE_DEFAULT" for i in issues):
        suggestions.append("Replace mutable default arguments with None to prevent shared-state bugs.")
    if complexity > 20:
        suggestions.append(f"Module complexity is {complexity} (HIGH); consider decomposing large branches.")
    if not suggestions:
        suggestions.append("No high-risk static issues found; keep docstrings and unit tests up to date.")

    if public_classes:
        test_recs.append(f"Add unit tests covering public classes: {', '.join(public_classes[:6])}.")
    if public_funcs:
        test_recs.append(f"Test edge cases and invalid inputs for: {', '.join(public_funcs[:6])}.")
    if any(i.category == "bug_risk" for i in issues):
        test_recs.append("Add regression tests for each flagged bug-risk pattern before refactoring.")
    if not test_recs:
        test_recs.append(f"Run `python -m py_compile {file_path}` and add a smoke test verifying import.")

    doc_lines = [
        f"# {file_path}",
        "",
        f"- **Language:** `python` | **Lines:** {len(lines)} | **Complexity:** {complexity} ({_complexity_label(complexity)})",
        f"- **Issues:** {sum(1 for i in issues if i.severity == 'error')} error(s), "
        f"{sum(1 for i in issues if i.severity == 'warning')} warning(s), "
        f"{sum(1 for i in issues if i.severity == 'info')} info",
    ]
    mod_doc = ast.get_docstring(tree)
    if mod_doc:
        doc_lines.extend(["", mod_doc.strip()])
    if symbols:
        doc_lines.extend(["", "## Symbols"])
        for sym in symbols[:40]:
            args = f"({', '.join(sym['args'])})" if "args" in sym else ""
            doc_lines.append(f"- `{sym['kind']}` **`{sym['name']}{args}`** (line {sym['line']})")
    if dependencies:
        uniq = sorted({f"{d['module']} ({d['kind']})" for d in dependencies})
        doc_lines.extend(["", "## Dependencies"])
        for dep in uniq[:30]:
            doc_lines.append(f"- `{dep}`")

    return FileAnalysis(
        file_path=file_path, language="python", syntax_ok=syntax_ok,
        line_count=len(lines), size_bytes=len(content.encode("utf-8")),
        sha256=sha256_text(content), complexity_score=complexity,
        complexity_label=_complexity_label(complexity),
        symbols=symbols, dependencies=dependencies, issues=issues,
        suggestions=suggestions, test_recommendations=test_recs,
        documentation_md="\n".join(doc_lines) + "\n",
    )


class _SimpleHTMLInspector(HTMLParser):
    VOID_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: List[Tuple[str, int]] = []
        self.ids: Dict[str, int] = {}
        self.issues: List[CodeIssue] = []
        self.has_title = False
        self.tags_seen = 0

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        self.tags_seen += 1
        line, col = self.getpos()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        t = tag.lower()
        if t == "title":
            self.has_title = True
        if t == "script" and not attr_map.get("src"):
            self.issues.append(CodeIssue(
                code="HTML_INLINE_SCRIPT", severity="info", line=line, column=col + 1,
                message="Inline <script> block detected.",
                explanation="Inline scripts complicate Content Security Policy (CSP) and static review.",
                suggestion="Prefer external JS files under static/js/ when feasible.",
                category="security",
            ))
        for k in attr_map:
            if k.startswith("on"):
                self.issues.append(CodeIssue(
                    code="HTML_INLINE_HANDLER", severity="warning", line=line, column=col + 1,
                    message=f"Inline event handler '{k}' on <{t}>.",
                    explanation="Inline handlers bypass CSP script policies and increase XSS surface.",
                    suggestion="Bind events with addEventListener() in a dedicated JS module.",
                    category="security",
                ))
        if t == "img" and "alt" not in attr_map:
            self.issues.append(CodeIssue(
                code="HTML_IMG_NO_ALT", severity="warning", line=line, column=col + 1,
                message="<img> tag is missing an alt attribute.",
                explanation="Missing alt text degrades accessibility and fails when images cannot load.",
                suggestion="Add a descriptive alt=\"...\" attribute (or alt=\"\" for decorative images).",
                category="accessibility",
            ))
        el_id = attr_map.get("id", "").strip()
        if el_id:
            if el_id in self.ids:
                self.issues.append(CodeIssue(
                    code="HTML_DUPLICATE_ID", severity="warning", line=line, column=col + 1,
                    message=f"Duplicate element id '{el_id}' (first seen on line {self.ids[el_id]}).",
                    explanation="HTML IDs must be unique; duplicate IDs break getElementById() and labels.",
                    suggestion=f"Rename one of the elements using id='{el_id}'.",
                    category="bug_risk",
                ))
            else:
                self.ids[el_id] = line
        if t not in self.VOID_TAGS:
            self.stack.append((t, line))

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        line, col = self.getpos()
        if t in self.VOID_TAGS:
            return
        if not self.stack:
            self.issues.append(CodeIssue(
                code="HTML_STRAY_CLOSE", severity="warning", line=line, column=col + 1,
                message=f"Unexpected closing tag </{t}>.",
                explanation="Closing a tag that is not open can break layout or DOM nesting.",
                suggestion=f"Remove the stray </{t}> or add its matching opening tag.",
                category="syntax",
            ))
            return
        if self.stack[-1][0] == t:
            self.stack.pop()
            return
        for idx in range(len(self.stack) - 1, -1, -1):
            if self.stack[idx][0] == t:
                unclosed = self.stack[idx + 1:]
                for ut, ul in unclosed:
                    self.issues.append(CodeIssue(
                        code="HTML_UNCLOSED_TAG", severity="warning", line=ul, column=1,
                        message=f"Tag <{ut}> opened on line {ul} was closed implicitly by </{t}>.",
                        explanation="Mismatched nesting can lead to inconsistent browser DOM trees.",
                        suggestion=f"Explicitly close <{ut}> before </{t}>.",
                        category="syntax",
                    ))
                del self.stack[idx:]
                return


def _analyze_html(content: str, file_path: str) -> FileAnalysis:
    lines = content.splitlines()
    # Strip Jinja blocks before structural HTML parsing so templates don't trigger false syntax errors
    sanitized = re.sub(r"\{#.*?#\}", "", content, flags=re.DOTALL)
    sanitized = re.sub(r"\{%.*?%\}", "", sanitized, flags=re.DOTALL)
    sanitized = re.sub(r"\{\{.*?\}\}", "placeholder", sanitized, flags=re.DOTALL)
    inspector = _SimpleHTMLInspector()
    syntax_ok = True
    try:
        inspector.feed(sanitized)
    except Exception as exc:
        syntax_ok = False
        inspector.issues.append(CodeIssue(
            code="HTML_PARSE_ERROR", severity="error", line=1, column=1,
            message=f"HTML parse error: {exc}",
            explanation="The HTML parser encountered malformed markup.",
            suggestion="Check unclosed quotes or broken angle brackets.",
            category="syntax",
        ))
    issues = inspector.issues
    for tag, ul in inspector.stack[:10]:
        issues.append(CodeIssue(
            code="HTML_UNCLOSED_TAG", severity="warning", line=ul, column=1,
            message=f"Unclosed <{tag}> tag opened on line {ul}.",
            explanation="Unclosed elements can alter sibling layout across browsers.",
            suggestion=f"Add a matching </{tag}> closing tag.",
            category="syntax",
        ))
    _scan_todos(lines, issues)
    suggestions = ["Keep IDs unique, prefer external scripts, and verify keyboard/alt accessibility."]
    test_recs = [
        f"Render '{file_path}' via Flask test client and assert HTTP 200 without template errors.",
        "Verify critical DOM IDs expected by associated JavaScript exist uniquely.",
    ]
    doc = (
        f"# {file_path}\n\n"
        f"- **Language:** `html` | **Lines:** {len(lines)} | **Tags parsed:** {inspector.tags_seen}\n"
        f"- **Unique IDs:** {len(inspector.ids)} | **Issues:** {len(issues)}\n"
    )
    return FileAnalysis(
        file_path=file_path, language="html", syntax_ok=syntax_ok,
        line_count=len(lines), size_bytes=len(content.encode("utf-8")),
        sha256=sha256_text(content), complexity_score=max(1, inspector.tags_seen // 5),
        complexity_label=_complexity_label(max(1, inspector.tags_seen // 5)),
        symbols=[{"kind": "id", "name": k, "line": v} for k, v in list(inspector.ids.items())[:30]],
        dependencies=[], issues=issues, suggestions=suggestions,
        test_recommendations=test_recs, documentation_md=doc,
    )


def _analyze_css(content: str, file_path: str) -> FileAnalysis:
    lines = content.splitlines()
    issues: List[CodeIssue] = []
    syntax_ok = True
    no_comments = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), content, flags=re.DOTALL)
    if "/*" in no_comments:
        syntax_ok = False
        issues.append(CodeIssue(
            code="CSS_UNCLOSED_COMMENT", severity="error", line=1, column=1,
            message="Unclosed CSS comment '/*' detected.",
            explanation="An unclosed comment hides all following CSS rules from the browser.",
            suggestion="Add the missing '*/' terminator.",
            category="syntax",
        ))
    opens = no_comments.count("{")
    closes = no_comments.count("}")
    if opens != closes:
        syntax_ok = False
        issues.append(CodeIssue(
            code="CSS_UNBALANCED_BRACES", severity="error", line=1, column=1,
            message=f"Unbalanced braces: {opens} '{{' vs {closes} '}}'.",
            explanation="Mismatched braces break subsequent selectors and media queries.",
            suggestion="Check every rule block and @media block for a matching closing brace.",
            category="syntax",
        ))
    important_count = len(re.findall(r"!important\b", no_comments))
    if important_count > 3:
        issues.append(CodeIssue(
            code="CSS_EXCESS_IMPORTANT", severity="info", line=1, column=1,
            message=f"Found {important_count} uses of !important.",
            explanation="Overusing !important makes cascade overrides hard to reason about.",
            suggestion="Prefer cleaner selector specificity or design token variables.",
            category="maintainability",
        ))
    for m in re.finditer(r"([^{}]+)\{\s*\}", no_comments):
        ln = no_comments.count("\n", 0, m.start()) + 1
        issues.append(CodeIssue(
            code="CSS_EMPTY_RULE", severity="info", line=ln, column=1,
            message=f"Empty CSS rule for '{m.group(1).strip()[:50]}'.",
            explanation="Empty rules add bytes without applying any styling.",
            suggestion="Remove the unused selector or add its declarations.",
            category="maintainability",
        ))
    _scan_todos(lines, issues)
    doc = (
        f"# {file_path}\n\n"
        f"- **Language:** `css` | **Lines:** {len(lines)} | **Rule blocks:** {opens}\n"
        f"- **!important count:** {important_count} | **Issues:** {len(issues)}\n"
    )
    return FileAnalysis(
        file_path=file_path, language="css", syntax_ok=syntax_ok,
        line_count=len(lines), size_bytes=len(content.encode("utf-8")),
        sha256=sha256_text(content), complexity_score=max(1, opens // 4),
        complexity_label=_complexity_label(max(1, opens // 4)),
        issues=issues,
        suggestions=["Use CSS custom properties from tokens.css and minimize !important overrides."],
        test_recommendations=[f"Load a page referencing '{file_path}' and check desktop/mobile responsive layout."],
        documentation_md=doc,
    )


def _check_delimiter_balance(text: str) -> Optional[Tuple[str, int]]:
    pairs = {"(": ")", "[": "]", "{": "}"}
    stack: List[Tuple[str, int]] = []
    line = 1
    i = 0
    n = len(text)
    in_str: Optional[str] = None
    in_line_comment = False
    in_block_comment = False
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "\n":
            line += 1
            in_line_comment = False
            i += 1
            continue
        if in_line_comment:
            i += 1
            continue
        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch == "/" and nxt == "/":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch in ("'", '"', "`"):
            in_str = ch
            i += 1
            continue
        if ch in pairs:
            stack.append((ch, line))
        elif ch in pairs.values():
            if not stack or pairs[stack[-1][0]] != ch:
                return f"Unexpected closing delimiter '{ch}'", line
            stack.pop()
        i += 1
    if in_block_comment:
        return "Unclosed block comment '/*'", line
    if stack:
        opener, ln = stack[-1]
        return f"Unclosed delimiter '{opener}' opened on line {ln}", ln
    return None


def _analyze_javascript(content: str, file_path: str) -> FileAnalysis:
    lines = content.splitlines()
    issues: List[CodeIssue] = []
    syntax_ok = True
    bal = _check_delimiter_balance(content)
    if bal is not None:
        syntax_ok = False
        msg, ln = bal
        issues.append(CodeIssue(
            code="JS_UNBALANCED_DELIMITER", severity="error", line=ln, column=1,
            message=msg,
            explanation="Mismatched brackets, braces, or comments prevent JavaScript from parsing.",
            suggestion="Verify closing (), [], {}, and block comments near the reported line.",
            category="syntax",
        ))
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("//"):
            continue
        for code, sev, pat, msg, expl, sugg in _JS_DANGEROUS_PATTERNS:
            m = pat.search(line)
            if m:
                issues.append(CodeIssue(
                    code=code, severity=sev, line=idx, column=m.start() + 1,
                    message=msg, explanation=expl, suggestion=sugg,
                    category="security" if sev in ("error", "warning") else "maintainability",
                ))
    _scan_todos(lines, issues)
    funcs = re.findall(r"\bfunction\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(", content)
    complexity = 1 + len(re.findall(r"\b(if|for|while|case|catch)\b|&&|\|\|", content))
    doc = (
        f"# {file_path}\n\n"
        f"- **Language:** `javascript` | **Lines:** {len(lines)} | **Complexity:** {complexity} ({_complexity_label(complexity)})\n"
        f"- **Functions:** {len(funcs)} | **Issues:** {len(issues)}\n"
    )
    return FileAnalysis(
        file_path=file_path, language="javascript", syntax_ok=syntax_ok,
        line_count=len(lines), size_bytes=len(content.encode("utf-8")),
        sha256=sha256_text(content), complexity_score=complexity,
        complexity_label=_complexity_label(complexity),
        symbols=[{"kind": "function", "name": f, "line": 0} for f in funcs[:30]],
        issues=issues,
        suggestions=["Escape all dynamic strings before DOM insertion and avoid eval()/new Function()."],
        test_recommendations=[f"Manually exercise UI controls wired by '{file_path}' and check console errors."],
        documentation_md=doc,
    )


def _analyze_json(content: str, file_path: str) -> FileAnalysis:
    lines = content.splitlines()
    issues: List[CodeIssue] = []
    syntax_ok = True
    top_type = "unknown"
    top_keys: List[str] = []

    def _dup_hook(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
        seen: Set[str] = set()
        out: Dict[str, Any] = {}
        for k, v in pairs:
            if k in seen:
                issues.append(CodeIssue(
                    code="JSON_DUPLICATE_KEY", severity="warning", line=1, column=1,
                    message=f"Duplicate JSON key '{k}'.",
                    explanation="Standard JSON parsers silently overwrite earlier duplicate keys.",
                    suggestion=f"Remove or rename the duplicate key '{k}'.",
                    category="bug_risk",
                ))
            seen.add(k)
            out[k] = v
        return out

    try:
        parsed = json.loads(content, object_pairs_hook=_dup_hook)
        top_type = type(parsed).__name__
        if isinstance(parsed, dict):
            top_keys = [str(k) for k in list(parsed.keys())[:30]]
    except json.JSONDecodeError as exc:
        syntax_ok = False
        issues.append(CodeIssue(
            code="JSON_SYNTAX_ERROR", severity="error", line=exc.lineno, column=exc.colno,
            message=f"JSONDecodeError: {exc.msg}",
            explanation=f"Invalid JSON syntax at line {exc.lineno}, column {exc.colno}: {exc.msg}.",
            suggestion="Check trailing commas, missing quotes, or mismatched braces.",
            category="syntax",
        ))
    doc = (
        f"# {file_path}\n\n"
        f"- **Language:** `json` | **Lines:** {len(lines)} | **Root type:** `{top_type}`\n"
        + (f"- **Keys:** {', '.join(f'`{k}`' for k in top_keys[:15])}\n" if top_keys else "")
    )
    return FileAnalysis(
        file_path=file_path, language="json", syntax_ok=syntax_ok,
        line_count=len(lines), size_bytes=len(content.encode("utf-8")),
        sha256=sha256_text(content), complexity_score=max(1, len(top_keys) // 3),
        complexity_label=_complexity_label(max(1, len(top_keys) // 3)),
        symbols=[{"kind": "key", "name": k, "line": 0} for k in top_keys],
        issues=issues,
        suggestions=["Validate configuration JSON against module schemas after edits."],
        test_recommendations=[f"Load '{file_path}' via json.loads() in a config validation test."],
        documentation_md=doc,
    )


def analyze_content(content: str, file_path: str, language: Optional[str] = None) -> FileAnalysis:
    """Dispatch read-only static analysis based on file language."""
    lang = detect_language(file_path, explicit=language)
    if lang == "python":
        return _analyze_python(content, file_path)
    if lang == "html":
        return _analyze_html(content, file_path)
    if lang == "css":
        return _analyze_css(content, file_path)
    if lang == "javascript":
        return _analyze_javascript(content, file_path)
    if lang == "json":
        return _analyze_json(content, file_path)
    raise ValueError(f"Unsupported language '{lang}'.")
