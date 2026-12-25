"""
DARCK NEURAL CORE — Ghost Agent Safety Layer (Phase 13)

Path confinement, sensitive-file guards, backup-before-write, reversible trash
journal for deletions, atomic writes, and a deliberately small allowlisted
command runner. No shell is used and no downloaded code is executed.
"""

from __future__ import annotations

import fnmatch
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SAFE_ENV = {
    "PATH": os.environ.get("PATH", ""),
    "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
    "PYTHONNOUSERSITE": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "TEMP": os.environ.get("TEMP", os.environ.get("TMP", "")),
    "TMP": os.environ.get("TEMP", os.environ.get("TMP", "")),
}


class SafetyError(Exception):
    """Raised when an action violates the Ghost Agent safety policy."""


class GhostSafety:
    def __init__(self, config: Any) -> None:
        self.config = config
        self.base_dir = Path(config.base_dir).resolve()
        self.backup_dir = Path(config.resolved_backup_dir()).resolve()
        self.trash_dir = Path(config.resolved_trash_dir()).resolve()
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        self.trash_dir.mkdir(parents=True, exist_ok=True)
        self._trash_manifests = self.trash_dir / "_manifests"
        self._trash_manifests.mkdir(parents=True, exist_ok=True)

    # --------------------------------------------------------------- paths

    def resolve_project_path(self, rel_path: str, must_exist: bool = True) -> Path:
        raw = str(rel_path or "").strip()
        if not raw:
            raise SafetyError("A file path is required.")
        if "\x00" in raw:
            raise SafetyError("Path contains a null byte.")
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = self.base_dir / candidate
        try:
            candidate = candidate.resolve()
        except OSError as exc:
            raise SafetyError(f"Path cannot be resolved: {exc}") from exc
        try:
            candidate.relative_to(self.base_dir)
        except ValueError as exc:
            raise SafetyError(f"Path '{rel_path}' escapes the project root and is blocked.") from exc

        rel = candidate.relative_to(self.base_dir).as_posix()
        blocked = self._block_reason(rel)
        if blocked:
            raise SafetyError(f"Path '{rel}' is blocked by safety policy: {blocked}.")
        if must_exist and not candidate.exists():
            raise SafetyError(f"Path '{rel}' does not exist.")
        if must_exist and not candidate.is_file():
            raise SafetyError(f"Path '{rel}' is not a regular file.")
        return candidate

    def _is_internal_dir(self, rel: str) -> bool:
        internal = (
            "data/ghost_agent/backups",
            "data/ghost_agent/trash",
            "data/ghost_agent/inbox",
        )
        return any(rel == item or rel.startswith(item + "/") for item in internal)

    def _block_reason(self, rel: str) -> Optional[str]:
        parts = rel.split("/")
        for part in parts[:-1]:
            if part in self.config.blocked_dir_names:
                return f"ignored directory '{part}'"
        if self._is_internal_dir(rel) and not rel.startswith("data/ghost_agent/inbox/"):
            # Internal Ghost data is not project content; reads of inbox documents
            # are allowed through the dedicated document flow, edits are not.
            return "Ghost Agent internal data directory"
        name = Path(rel).name
        for pattern in self.config.blocked_file_patterns:
            if fnmatch.fnmatch(name.lower(), pattern.lower()):
                return f"sensitive file pattern '{pattern}'"
        if name.lower() == ".env" or name.lower().startswith(".env.") and not (
            name.lower() in (".env.example", ".env.sample", ".env.template")
        ):
            return "environment secret file"
        return None

    def ensure_project_file(self, rel_path: str) -> Path:
        return self.resolve_project_path(rel_path, must_exist=True)

    # ------------------------------------------------------------ backups/trash

    def _unique(self, directory: Path, stem: str, suffix: str) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        candidate = directory / f"{stem}{suffix}"
        if not candidate.exists():
            return candidate
        token = uuid.uuid4().hex[:8]
        return directory / f"{stem}.{token}{suffix}"

    def backup_file(self, path: Path, reason: str = "") -> Path:
        if not path.exists() or not path.is_file():
            raise SafetyError(f"Cannot back up missing file '{path}'.")
        digest = self._sha256_file(path)
        rel = path.relative_to(self.base_dir).as_posix() if self._is_within(path, self.base_dir) else path.name
        safe_rel = rel.replace("/", "__")
        stem = f"{safe_rel}.{int(time.time())}.{digest[:12]}"
        target = self._unique(self.backup_dir, stem, ".bak")
        shutil.copy2(path, target)
        return target

    def trash_file(
        self,
        path: Path,
        *,
        change_id: str,
        workflow_id: str,
        step_id: str,
        operation: str,
        actor: str,
        reason: str = "",
    ) -> Tuple[Path, Path]:
        """Move a file to trash and write a reversible manifest. Returns (trash_path, manifest_path)."""

        if not path.exists() or not path.is_file():
            raise SafetyError(f"Cannot trash missing file '{path}'.")
        rel = path.relative_to(self.base_dir).as_posix() if self._is_within(path, self.base_dir) else path.name
        safe_rel = rel.replace("/", "__")
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        target_dir = self.trash_dir / stamp
        target_dir.mkdir(parents=True, exist_ok=True)
        target = self._unique(target_dir, safe_rel, ".trash")
        manifest_path = self._trash_manifests / f"{change_id}.json"
        manifest = {
            "change_id": change_id,
            "workflow_id": workflow_id,
            "step_id": step_id,
            "operation": operation,
            "original_path": rel,
            "trash_path": str(target),
            "actor": actor,
            "reason": reason,
            "deleted_at": utc_now_iso(),
            "sha256": self._sha256_file(path),
            "size_bytes": path.stat().st_size,
        }
        shutil.move(str(path), str(target))
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return target, manifest_path

    def restore_from_manifest(self, manifest_path: Path) -> bool:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        original = self.base_dir / manifest["original_path"]
        trash = Path(manifest["trash_path"])
        if not trash.exists():
            return False
        original.parent.mkdir(parents=True, exist_ok=True)
        if original.exists():
            current = self._sha256_file(original) if original.is_file() else None
            if current and current != manifest.get("sha256"):
                raise SafetyError(
                    f"Refusing restore: '{original}' changed after deletion; manual review required."
                )
        shutil.move(str(trash), str(original))
        manifest_path.write_text(
            json.dumps({**manifest, "restored_at": utc_now_iso(), "restored": True}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return True

    # ----------------------------------------------------------------- writes

    def write_atomic(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.ghost_tmp_{uuid.uuid4().hex[:8]}")
        try:
            # Write bytes to avoid Windows text-mode newline translation changing
            # the exact content/hash that was approved and verified.
            tmp.write_bytes(content.encode("utf-8"))
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    def ensure_backup(self, path: Path) -> Path:
        return self.backup_file(path)

    # -------------------------------------------------------------- commands

    def run_restricted_command(
        self,
        args: List[str],
        *,
        actor: str,
        timeout_s: Optional[float] = None,
        cwd: Optional[Path] = None,
    ) -> Dict[str, Any]:
        who = str(actor or "").strip()
        if not who:
            raise SafetyError("Explicit approved_by user identity is required to execute commands.")
        if not isinstance(args, list) or not args:
            raise SafetyError("Command arguments list is required.")
        clean = [str(a) for a in args]
        if any("\x00" in a for a in clean):
            raise SafetyError("Invalid null byte in command arguments.")
        if not self.config.allow_restricted_commands:
            raise SafetyError("Restricted command execution is disabled in configuration.")

        normalized = self._normalize_command(clean)
        cap = min(float(timeout_s or self.config.command_timeout_s), float(self.config.command_timeout_s))
        started = time.time()
        timed_out = False
        exit_code: Optional[int] = None
        output = ""
        try:
            proc = subprocess.run(
                normalized,
                cwd=str(cwd or self.base_dir),
                env=SAFE_ENV,
                shell=False,
                capture_output=True,
                text=True,
                timeout=cap,
                check=False,
            )
            exit_code = proc.returncode
            output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[:8000]
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            output = f"Command timed out after {cap:.1f}s. {(exc.stdout or '')}"[:8000]
        except OSError as exc:
            output = f"Execution error: {exc}"

        return {
            "ok": (not timed_out) and exit_code is not None and exit_code == 0,
            "command": normalized,
            "requested_command": clean,
            "approved_by": who,
            "exit_code": exit_code,
            "timed_out": timed_out,
            "duration_s": round(time.time() - started, 3),
            "output_excerpt": output,
            "downloaded_code_executed": False,
        }

    def _normalize_command(self, args: List[str]) -> List[str]:
        allowed = {str(c) for c in self.config.allowed_commands}
        if not args:
            raise SafetyError("Command arguments list is required.")
        first = args[0]
        if first in allowed:
            return [sys.executable, "-m", *args]
        if first in ("python", "python3") and len(args) >= 3 and args[1] == "-m" and args[2] in allowed:
            return [sys.executable, "-m", *args[2:]]
        raise SafetyError(
            "Command is not allowlisted. Allowed module commands: "
            + ", ".join(sorted(allowed))
            + ". Downloaded or arbitrary code is never executed."
        )

    # ----------------------------------------------------------------- system

    def assert_system_change_allowed(self, requested_change: str = "") -> None:
        if self.config.deny_system_changes:
            raise SafetyError(
                "System configuration modifications are disabled by default. "
                "The Ghost Agent asks before such operations, but this deployment does not "
                "apply them; use a controlled administrator process instead."
            )

    # ----------------------------------------------------------------- utils

    @staticmethod
    def _sha256_file(path: Path) -> str:
        import hashlib

        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _is_within(path: Path, parent: Path) -> bool:
        try:
            path.resolve().relative_to(parent.resolve())
            return True
        except ValueError:
            return False


def utc_now_iso() -> str:
    from .models import utc_now_iso as _utc

    return _utc()