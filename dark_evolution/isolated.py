"""
DARCK NEURAL CORE — Dark Evolution Isolated Sandbox Runner & Old/New Comparator (Phase 10)

Runs generated proposal tests against ephemeral COPIES of the project:
- ``baseline`` sandbox gets the original file content.
- ``candidate`` sandbox gets the proposed content.
Production files are never written or executed against from here. Subprocesses use
``sys.executable -m unittest`` with ``shell=False``, a minimal environment and a timeout.
"""

from __future__ import annotations

import ast
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from code_intelligence.analyzers import analyze_content
from .models import DarkEvolutionConfig
from .patch_generator import public_symbol_names, sha256_text


def _read_exact(path: Path) -> str:
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
        return fh.read()


def _sandbox_env() -> Dict[str, str]:
    """Minimal deterministic environment; live credentials/secrets are never inherited."""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
    }
    if os.name == "nt":
        for key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP"):
            val = os.environ.get(key)
            if val:
                env[key] = val
    return env


def _sandbox_ignore(base_dir: Path, config: DarkEvolutionConfig):
    ignored_names = set(config.ignored_dirs) | {"__pycache__", ".git"}
    excluded_roots = {
        config.resolved_workspace_dir().resolve(),
        config.resolved_backup_dir().resolve(),
        config.resolved_db_path().resolve(),
    }
    base_resolved = base_dir.resolve()

    def _ignore(src: str, names: List[str]) -> List[str]:
        src_path = Path(src).resolve()
        skipped: List[str] = []
        for name in names:
            child = (src_path / name)
            try:
                child_resolved = child.resolve()
            except OSError:
                skipped.append(name)
                continue
            if name in ignored_names:
                skipped.append(name)
                continue
            if child_resolved in excluded_roots:
                skipped.append(name)
                continue
            # Never copy a directory that contains the workspace/backup roots.
            for root in excluded_roots:
                try:
                    if child.is_dir() and root != child_resolved and root.is_relative_to(child_resolved) and root.is_relative_to(base_resolved):
                        skipped.append(name)
                        break
                except (OSError, ValueError):
                    continue
        return skipped

    return _ignore


def _copy_project(base_dir: Path, destination: Path, config: DarkEvolutionConfig) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        base_dir,
        destination,
        ignore=_sandbox_ignore(base_dir, config),
        symlinks=False,
    )


def _run_variant(
    root: Path,
    rel_path: str,
    content: str,
    test_filename: str,
    test_code: str,
    timeout_s: float,
) -> Dict[str, Any]:
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="") as fh:
        fh.write(content)

    tests_dir = root / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)
    init_file = tests_dir / "__init__.py"
    if not init_file.exists():
        init_file.write_text("", encoding="utf-8")
    test_path = tests_dir / test_filename
    with open(test_path, "w", encoding="utf-8", newline="") as fh:
        fh.write(test_code)

    cmd = [
        sys.executable,
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests",
        "-t",
        ".",
        "-p",
        test_filename,
        "-v",
    ]
    started = time.monotonic()
    timed_out = False
    exit_code: Optional[int] = None
    output = ""
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(root),
            env=_sandbox_env(),
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1.0, min(float(timeout_s), 120.0)),
            check=False,
        )
        exit_code = proc.returncode
        output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        out = exc.stdout or ""
        err = exc.stderr or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", errors="replace")
        if isinstance(err, bytes):
            err = err.decode("utf-8", errors="replace")
        output = f"Isolated test run timed out after {timeout_s:.1f}s.\n{out}\n{err}".strip()
    except OSError as exc:
        output = f"Isolated test execution error: {exc}"
    duration_ms = int((time.monotonic() - started) * 1000)

    passed = (not timed_out) and exit_code == 0
    return {
        "passed": passed,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "duration_ms": duration_ms,
        "output": output,
        "command": cmd,
        "target_sha256_after": sha256_text(_read_exact(target)) if target.exists() else "",
    }


def run_isolated_tests(
    base_dir: Path | str,
    config: DarkEvolutionConfig,
    rel_path: str,
    original: str,
    proposed: str,
    test_filename: str,
    test_code: str,
) -> Dict[str, Any]:
    """
    Execute the generated test in baseline + candidate sandboxes and return raw results.

    Never writes outside the ephemeral sandbox directory, which is removed afterward.
    """
    base = Path(base_dir).resolve()
    workspace_parent = config.resolved_workspace_dir()
    workspace_parent.mkdir(parents=True, exist_ok=True)
    sandbox_root = Path(tempfile.mkdtemp(prefix="evo_run_", dir=str(workspace_parent)))
    started = time.monotonic()
    try:
        baseline_root = sandbox_root / "baseline"
        candidate_root = sandbox_root / "candidate"
        _copy_project(base, baseline_root, config)
        _copy_project(base, candidate_root, config)

        baseline = _run_variant(baseline_root, rel_path, original, test_filename, test_code, config.test_timeout_s)
        candidate = _run_variant(candidate_root, rel_path, proposed, test_filename, test_code, config.test_timeout_s)

        baseline_out = baseline["output"][-3500:] if baseline["output"] else ""
        candidate_out = candidate["output"][-3500:] if candidate["output"] else ""
        combined = (
            f"=== BASELINE (original content) — {'PASS' if baseline['passed'] else 'FAIL'} · exit={baseline['exit_code']} ===\n"
            f"{baseline_out}\n\n"
            f"=== CANDIDATE (proposed content) — {'PASS' if candidate['passed'] else 'FAIL'} · exit={candidate['exit_code']} ===\n"
            f"{candidate_out}"
        ).strip()

        # Guard: candidate sandbox really contained the proposed bytes.
        sandbox_ok = candidate["target_sha256_after"] == sha256_text(proposed)
        candidate_passed = bool(candidate["passed"] and sandbox_ok)
        if not sandbox_ok:
            combined += "\nERROR: candidate sandbox content hash did not match the proposed content."

        return {
            "baseline_passed": bool(baseline["passed"]),
            "candidate_passed": candidate_passed,
            "baseline_exit_code": baseline["exit_code"],
            "exit_code": candidate["exit_code"],
            "baseline_timed_out": bool(baseline["timed_out"]),
            "timed_out": bool(candidate["timed_out"]),
            "baseline_duration_ms": baseline["duration_ms"],
            "duration_ms": int((time.monotonic() - started) * 1000),
            "output_excerpt": combined[:8000],
            "workspace_path": str(sandbox_root),
            "command": candidate["command"],
        }
    finally:
        shutil.rmtree(sandbox_root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Old vs. new implementation comparator
# ---------------------------------------------------------------------------


def _side_metrics(rel_path: str, content: str) -> Dict[str, Any]:
    analysis = analyze_content(content, rel_path).to_dict()
    metrics: Dict[str, Any] = {
        "line_count": int(analysis.get("line_count") or 0),
        "non_empty_lines": sum(1 for ln in content.splitlines() if ln.strip()),
        "complexity_score": int(analysis.get("complexity_score") or 0),
        "complexity_label": analysis.get("complexity_label", ""),
        "syntax_ok": bool(analysis.get("syntax_ok")),
        "issue_counts": dict(analysis.get("issue_counts") or {}),
        "issues_total": len(analysis.get("issues") or []),
    }
    if rel_path.lower().endswith(".py"):
        try:
            tree = ast.parse(content)
            functions = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
            imports = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
            documented = sum(
                1 for n in tree.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and ast.get_docstring(n)
            )
            metrics.update(
                {
                    "function_count": len(functions),
                    "class_count": len(classes),
                    "import_count": len(imports),
                    "documented_definitions": documented,
                    "public_symbols": public_symbol_names(content),
                }
            )
        except SyntaxError:
            metrics.update(
                {
                    "function_count": 0,
                    "class_count": 0,
                    "import_count": 0,
                    "documented_definitions": 0,
                    "public_symbols": [],
                }
            )
    return metrics


def _diff_stats(diff_text: str) -> Dict[str, int]:
    additions = 0
    deletions = 0
    hunks = 0
    for line in diff_text.splitlines():
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("@@"):
            hunks += 1
        elif line.startswith("+"):
            additions += 1
        elif line.startswith("-"):
            deletions += 1
    return {"additions": additions, "deletions": deletions, "hunks": hunks}


def compare_sources(
    rel_path: str,
    original: str,
    proposed: str,
    unified_diff: str,
    baseline_passed: Optional[bool] = None,
    candidate_passed: Optional[bool] = None,
    run_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Build a structured old-vs-new comparison report from static metrics + test results."""
    old = _side_metrics(rel_path, original)
    new = _side_metrics(rel_path, proposed)
    diff_stats = _diff_stats(unified_diff)
    added_symbols = sorted(set(new.get("public_symbols") or []) - set(old.get("public_symbols") or []))
    removed_symbols = sorted(set(old.get("public_symbols") or []) - set(new.get("public_symbols") or []))

    old_errors = int((old.get("issue_counts") or {}).get("error", 0))
    new_errors = int((new.get("issue_counts") or {}).get("error", 0))
    old_warnings = int((old.get("issue_counts") or {}).get("warning", 0))
    new_warnings = int((new.get("issue_counts") or {}).get("warning", 0))

    if candidate_passed is None:
        conclusion = "Isolated tests have not been run yet; comparison is static only."
    elif candidate_passed and baseline_passed is False:
        conclusion = (
            "Candidate tests PASSED while the baseline failed — the generated test confirms the proposed "
            "change addresses the identified issue."
        )
    elif candidate_passed:
        conclusion = (
            "Candidate tests PASSED (baseline also passed) — no regression observed in the generated isolated test."
        )
    else:
        conclusion = (
            "Candidate tests FAILED — deployment is blocked. Revise or reject the proposal; production was not modified."
        )

    return {
        "file_path": rel_path,
        "sha256": {"original": sha256_text(original), "proposed": sha256_text(proposed)},
        "diff": diff_stats,
        "old": old,
        "new": new,
        "delta": {
            "lines": int(new["line_count"]) - int(old["line_count"]),
            "complexity": int(new["complexity_score"]) - int(old["complexity_score"]),
            "errors": new_errors - old_errors,
            "warnings": new_warnings - old_warnings,
            "public_symbols_added": added_symbols,
            "public_symbols_removed": removed_symbols,
        },
        "tests": {
            "run_id": run_id,
            "baseline_passed": baseline_passed,
            "candidate_passed": candidate_passed,
        },
        "conclusion": conclusion,
    }
