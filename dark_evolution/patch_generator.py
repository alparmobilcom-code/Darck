"""
DARCK NEURAL CORE — Dark Evolution Patch & Test Generator (Phase 10)
Deterministic, rule-based patch proposals for auto-patchable findings plus generated
unittest verification code. Generation is pure text transformation (no execution)
and validates that Python results still parse before a proposal is ever stored.
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import re
from typing import Any, Dict, List, Optional, Tuple


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def unified_diff_for(rel_path: str, original: str, proposed: str) -> str:
    return "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            proposed.splitlines(keepends=True),
            fromfile=f"a/{rel_path}",
            tofile=f"b/{rel_path}",
            n=3,
        )
    )


def public_symbol_names(content: str) -> List[str]:
    """Return top-level function/class names for a Python source string."""
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []
    return sorted(
        {
            node.name
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and not node.name.startswith("_")
        }
    )


def _validate_python(proposed: str, rel_path: str, patch_kind: str) -> None:
    try:
        ast.parse(proposed)
    except SyntaxError as exc:
        raise ValueError(
            f"Generated patch ({patch_kind}) for {rel_path} would break Python syntax: {exc.msg} (line {exc.lineno})."
        ) from exc


def _apply_remove_unused_import(content: str, rel_path: str, finding: Dict[str, Any]) -> Tuple[str, str]:
    evidence = finding.get("evidence") or {}
    names = [str(n) for n in (evidence.get("names") or [])]
    if not names:
        raise ValueError("Finding has no import names to remove.")
    lines = content.splitlines(keepends=True)
    target_line = int(finding.get("line") or evidence.get("line") or 0)
    if target_line < 1 or target_line > len(lines):
        raise ValueError("Finding line is outside the current file content.")
    try:
        tree = ast.parse(content)
    except SyntaxError as exc:
        raise ValueError(f"Cannot patch file with a syntax error: {exc.msg}") from exc

    target_node: Optional[ast.stmt] = None
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)) and node.lineno == target_line:
            if isinstance(node, ast.Import):
                local_names = [a.asname or a.name.split(".")[0] for a in node.names]
            else:
                if node.level > 0 or (node.module or "") == "__future__":
                    continue
                local_names = [a.asname or a.name for a in node.names]
            if sorted(local_names) == sorted(names) or all(n in names for n in local_names):
                target_node = node
                break
    if target_node is None:
        raise ValueError("The unused import statement was not found at the expected line (file may have changed).")

    # Re-verify the names are genuinely unused in the current file before removing them.
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used.add(node.id)
        elif isinstance(node, ast.Attribute):
            root = node.value
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name):
                used.add(root.id)
    still_used = [n for n in names if n in used]
    if still_used:
        raise ValueError(f"Import name(s) {', '.join(still_used)} are now used; refusing to remove.")

    end_line = getattr(target_node, "end_lineno", target_node.lineno) or target_node.lineno
    new_lines = lines[: target_node.lineno - 1] + lines[end_line:]
    proposed = "".join(new_lines)
    _validate_python(proposed, rel_path, "remove_unused_import")
    if proposed == content:
        raise ValueError("Patch produced no change.")
    statement = "".join(lines[target_node.lineno - 1:end_line]).strip()
    explanation = (
        f"Removes the unused top-level import `{statement}` from {rel_path}. "
        "The imported name is never referenced anywhere in the module, so the import only adds startup cost "
        "and obscures the real dependency list. Risk is low; if the import existed for an import-time side "
        "effect or dynamic lookup, reject this proposal. Rollback restores the exact original file from backup."
    )
    return proposed, explanation


def _apply_replace_bare_except(content: str, rel_path: str, finding: Dict[str, Any]) -> Tuple[str, str]:
    lines = content.splitlines(keepends=True)
    target_line = int(finding.get("line") or 0)
    if target_line < 1 or target_line > len(lines):
        raise ValueError("Finding line is outside the current file content.")
    raw = lines[target_line - 1]
    match = re.match(r"^([ \t]*)except[ \t]*:[ \t]*(#[^\r\n]*)?(\r?\n)?$", raw)
    if not match:
        raise ValueError("The bare 'except:' clause was not found at the expected line (file may have changed).")
    indent, comment, newline = match.group(1), match.group(2) or "", match.group(3) or ""
    replacement = f"{indent}except Exception:{('  ' + comment) if comment else ''}{newline}"
    new_lines = list(lines)
    new_lines[target_line - 1] = replacement
    proposed = "".join(new_lines)
    _validate_python(proposed, rel_path, "replace_bare_except")
    explanation = (
        f"Replaces the bare `except:` at {rel_path}:{target_line} with `except Exception:`. "
        "Bare except also catches KeyboardInterrupt and SystemExit, which can make the process "
        "unresponsive and hides unexpected control-flow exceptions. Catching Exception keeps normal "
        "error handling while allowing clean shutdown signals to propagate. Risk is low; rollback "
        "restores the exact original file from backup."
    )
    return proposed, explanation


_DOCSTRING_TEMPLATES = {
    "function": '"""Handle {name}.\n\n    Auto-documented public function proposed by Dark Evolution.\n    """',
    "class": '"""Represent {name}.\n\n    Auto-documented public class proposed by Dark Evolution.\n    """',
}


def _apply_add_docstring(content: str, rel_path: str, finding: Dict[str, Any]) -> Tuple[str, str]:
    evidence = finding.get("evidence") or {}
    name = str(evidence.get("name") or evidence.get("symbol") or "")
    if not name:
        raise ValueError("Finding has no symbol name for docstring generation.")
    try:
        tree = ast.parse(content)
    except SyntaxError as exc:
        raise ValueError(f"Cannot patch file with a syntax error: {exc.msg}") from exc

    target: Optional[ast.AST] = None
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
            target = node
            break
    if target is None:
        raise ValueError(f"Symbol '{name}' was not found at module top level (file may have changed).")
    if ast.get_docstring(target):  # type: ignore[arg-type]
        raise ValueError(f"Symbol '{name}' already has a docstring.")

    body = target.body  # type: ignore[attr-defined]
    if not body:
        raise ValueError(f"Symbol '{name}' has no body to document.")
    first = body[0]
    if first.lineno == target.lineno:  # type: ignore[attr-defined]
        raise ValueError(f"Symbol '{name}' is a one-line definition; cannot safely insert a docstring.")
    lines = content.splitlines(keepends=True)
    first_line = lines[first.lineno - 1]
    indent = re.match(r"^(\s*)", first_line).group(1)  # type: ignore[union-attr]
    kind = "class" if isinstance(target, ast.ClassDef) else "function"
    template = _DOCSTRING_TEMPLATES[kind].format(name=name)
    doc_lines = template.split("\n")
    newline = "\r\n" if "\r\n" in content else "\n"
    # Continuation lines in the template are indented relative to the closing quotes.
    rendered = [f"{indent}{doc_lines[0]}{newline}"]
    for extra in doc_lines[1:]:
        stripped = extra.lstrip()
        relative = len(extra) - len(stripped)
        rendered.append(f"{indent}{' ' * relative}{stripped}{newline}" if stripped else newline)
    new_lines = lines[: first.lineno - 1] + rendered + lines[first.lineno - 1:]
    proposed = "".join(new_lines)
    _validate_python(proposed, rel_path, "add_docstring")

    # Confirm the docstring is actually attached to the intended node after patching.
    try:
        new_tree = ast.parse(proposed)
        located = [
            n for n in new_tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == name
        ]
        if not located or not ast.get_docstring(located[0]):
            raise ValueError("Generated docstring did not attach correctly.")
    except SyntaxError as exc:
        raise ValueError(f"Generated docstring produced invalid syntax: {exc.msg}") from exc

    explanation = (
        f"Adds a minimal docstring to the public {kind} `{name}` in {rel_path}. "
        "Documenting public entry points improves the generated API documentation and makes the "
        "symbol's intent explicit for future maintainers. This is a documentation-only change with "
        "no runtime behavior impact; the wording can be refined later. Rollback restores the exact "
        "original file from backup."
    )
    return proposed, explanation


_AUTO_APPLIERS = {
    "remove_unused_import": _apply_remove_unused_import,
    "replace_bare_except": _apply_replace_bare_except,
    "add_docstring": _apply_add_docstring,
}


def generate_auto_patch(content: str, finding: Dict[str, Any]) -> Dict[str, str]:
    """
    Produce ``{"proposed_content", "explanation", "patch_kind"}`` for an auto-patchable finding.

    Raises ValueError if the finding cannot be safely transformed.
    """
    patch_kind = str(finding.get("patch_kind") or "")
    if patch_kind not in _AUTO_APPLIERS:
        raise ValueError(f"Finding patch kind '{patch_kind or 'none'}' is not auto-patchable.")
    if not finding.get("auto_patchable"):
        raise ValueError("Finding is not marked auto-patchable.")
    rel_path = str(finding.get("file_path") or "")
    proposed, explanation = _AUTO_APPLIERS[patch_kind](content, rel_path, finding)
    return {"proposed_content": proposed, "explanation": explanation, "patch_kind": patch_kind}


def manual_explanation(rel_path: str, explanation: str, rationale: str = "") -> str:
    base = (explanation or "").strip()
    if not base:
        base = (
            f"Manual change proposal for {rel_path}. Review the unified diff carefully before approving. "
            "No production file is touched until you explicitly approve, run isolated tests, and deploy."
        )
    if rationale.strip():
        base += f"\n\nRationale: {rationale.strip()}"
    return base


def generated_test_filename(proposal_id: int) -> str:
    return f"test_dark_evolution_proposal_{int(proposal_id)}.py"


def generate_patch_test(
    rel_path: str,
    original: str,
    proposed: str,
    patch_kind: str,
    evidence: Optional[Dict[str, Any]] = None,
    proposal_id: Optional[int] = None,
) -> str:
    """
    Generate a standalone unittest module for the proposal.

    The generated test runs ONLY inside an isolated sandbox copy: it resolves the target file
    relative to the test file's parent project so the production tree is never touched.
    """
    evidence = evidence or {}
    is_python = rel_path.lower().endswith(".py")
    is_json = rel_path.lower().endswith(".json")
    removed_imports = [str(n) for n in (evidence.get("names") or [])] if patch_kind == "remove_unused_import" else []
    expected_symbol = str(evidence.get("name") or evidence.get("symbol") or "") if patch_kind == "add_docstring" else ""
    preserved = public_symbol_names(original) if is_python else []
    label = f"P-{proposal_id}" if proposal_id is not None else "pending"

    lines: List[str] = [
        '"""',
        f"Auto-generated isolated verification tests for Dark Evolution proposal {label}.",
        f"Target: {rel_path} · patch kind: {patch_kind}",
        "This file is written ONLY into an ephemeral sandbox copy and is never added to production by the runner.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "import ast",
        "import hashlib",
        "import json",
        "import unittest",
        "from pathlib import Path",
        "",
        f"TARGET_REL = {rel_path!r}",
        "TARGET = Path(__file__).resolve().parent.parent / TARGET_REL",
        f"ORIGINAL_SHA256 = {sha256_text(original)!r}",
        f"PROPOSED_SHA256 = {sha256_text(proposed)!r}",
        f"PATCH_KIND = {patch_kind!r}",
        f"EXPECTED_SYMBOL = {expected_symbol!r}",
        f"REMOVED_IMPORT_NAMES = {removed_imports!r}",
        f"PRESERVED_PUBLIC_SYMBOLS = {preserved!r}",
        "",
        "",
        "class TestDarkEvolutionProposal(unittest.TestCase):",
        "    def _read(self) -> str:",
        "        with open(TARGET, 'r', encoding='utf-8', errors='replace', newline='') as fh:",
        "            return fh.read()",
        "",
        "    def test_target_exists_and_nonempty(self) -> None:",
        "        self.assertTrue(TARGET.is_file(), f'Target file missing: {TARGET_REL}')",
        "        self.assertTrue(self._read().strip(), 'Target file is empty')",
        "",
        "    def test_proposed_content_applied_in_sandbox(self) -> None:",
        "        source = self._read()",
        "        digest = hashlib.sha256(source.encode('utf-8')).hexdigest()",
        "        self.assertEqual(digest, PROPOSED_SHA256, 'Sandbox file does not match the proposed content')",
        "        self.assertNotEqual(digest, ORIGINAL_SHA256, 'Proposal did not change the file')",
        "",
        "    def test_patch_goal(self) -> None:",
        "        source = self._read()",
    ]

    if is_python:
        lines += [
            "        tree = ast.parse(source)",
            "        compile(source, TARGET_REL, 'exec')",
            "        if PATCH_KIND == 'remove_unused_import':",
            "            imported = set()",
            "            for node in tree.body:",
            "                if isinstance(node, ast.Import):",
            "                    imported.update(a.asname or a.name.split('.')[0] for a in node.names)",
            "                elif isinstance(node, ast.ImportFrom):",
            "                    imported.update(a.asname or a.name for a in node.names)",
            "            for name in REMOVED_IMPORT_NAMES:",
            "                self.assertNotIn(name, imported, f'Unused import {name} was not removed')",
            "        elif PATCH_KIND == 'replace_bare_except':",
            "            handlers = [n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)]",
            "            self.assertTrue(handlers, 'No exception handlers found after patch')",
            "            self.assertTrue(all(h.type is not None for h in handlers), 'A bare except handler remains')",
            "            self.assertTrue(",
            "                any(isinstance(h.type, ast.Name) and h.type.id == 'Exception' for h in handlers),",
            "                'Expected an except Exception handler',",
            "            )",
            "        elif PATCH_KIND == 'add_docstring':",
            "            matches = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == EXPECTED_SYMBOL]",
            "            self.assertTrue(matches, f'Symbol {EXPECTED_SYMBOL} not found')",
            "            self.assertTrue(ast.get_docstring(matches[0]), 'Docstring was not attached')",
            "        else:",
            "            self.assertTrue(source.strip(), 'Manual patch produced empty content')",
        ]
    elif is_json:
        lines += [
            "        json.loads(source)",
            "        self.assertTrue(source.strip(), 'JSON content is empty')",
        ]
    else:
        lines += [
            "        self.assertTrue(source.strip(), 'Patched content is empty')",
            "        self.assertNotEqual(hashlib.sha256(source.encode('utf-8')).hexdigest(), ORIGINAL_SHA256)",
        ]

    if is_python:
        lines += [
            "",
            "    def test_public_symbols_preserved(self) -> None:",
            "        tree = ast.parse(self._read())",
            "        names = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}",
            "        for symbol in PRESERVED_PUBLIC_SYMBOLS:",
            "            self.assertIn(symbol, names, f'Public symbol {symbol} was lost')",
        ]

    lines += [
        "",
        "",
        "if __name__ == '__main__':",
        "    unittest.main(verbosity=2)",
        "",
    ]
    return "\n".join(lines)
