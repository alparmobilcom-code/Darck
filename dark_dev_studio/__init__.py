"""DARCK NEURAL CORE — Dark Dev Studio (Phase 05)

Extends Code Intelligence with:
- Directory & dependency inspection
- Backup-first git-style diff before edits
- Rollback support
- Restricted test runner integration
- No refactoring of existing modules (additive wrapper over code_intelligence)
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

UTC = timezone.utc


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class DevStudioConfig:
    config_file: str = "config/dark_dev_studio.json"
    db_path: str = "data/dark_dev_studio.db"
    max_files_per_inspection: int = 200
    max_backups: int = 100
    rollback_enabled: bool = True
    test_runner: List[str] = None
    test_command_timeout_s: int = 60
    diff_context_lines: int = 3
    require_backup_before_edit: bool = True
    base_dir: str = ""

    def __post_init__(self):
        if self.test_runner is None:
            self.test_runner = ["unittest", "discover", "-s", "tests"]

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.max_files_per_inspection < 1:
            raise ValueError("max_files_per_inspection must be >= 1")
        if self.max_backups < 1:
            raise ValueError("max_backups must be >= 1")
        if self.test_command_timeout_s < 1:
            raise ValueError("test_command_timeout_s must be >= 1")
        if self.diff_context_lines < 0:
            raise ValueError("diff_context_lines must be >= 0")

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "config_file": self.config_file,
            "db_path": self.db_path,
            "max_files_per_inspection": self.max_files_per_inspection,
            "max_backups": self.max_backups,
            "rollback_enabled": self.rollback_enabled,
            "test_runner": list(self.test_runner),
            "test_command_timeout_s": self.test_command_timeout_s,
            "diff_context_lines": self.diff_context_lines,
            "require_backup_before_edit": self.require_backup_before_edit,
        }


def load_dev_studio_config(config_path=None, base_dir=None) -> DevStudioConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = DevStudioConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.is_file():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            allowed = set(DevStudioConfig.__dataclass_fields__.keys())
            for k, v in payload.items():
                if k in allowed and k != "base_dir":
                    if k == "test_runner" and isinstance(v, list):
                        setattr(cfg, k, list(v))
                    else:
                        setattr(cfg, k, v)
            cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_dev_studio_config(cfg: DevStudioConfig, config_path=None) -> Path:
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


class DevStudioStorage:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._init_schema()

    def _conn(self) -> sqlite3.Connection:
        if not getattr(self._local, "conn", None):
            conn = sqlite3.connect(str(self.db_path), timeout=10.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            self._local.conn = conn
        return self._local.conn

    def _init_schema(self) -> None:
        conn = self._conn()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS dev_inspections (
                id TEXT PRIMARY KEY,
                scope TEXT NOT NULL,
                item_count INTEGER,
                result TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_dev_inspections_scope ON dev_inspections(scope);
            CREATE TABLE IF NOT EXISTS dev_backups (
                id TEXT PRIMARY KEY,
                source_path TEXT NOT NULL,
                backup_path TEXT NOT NULL,
                sha256 TEXT,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_dev_backups_source ON dev_backups(source_path);
            CREATE TABLE IF NOT EXISTS dev_edits (
                id TEXT PRIMARY KEY,
                source_path TEXT NOT NULL,
                backup_id TEXT,
                unified_diff TEXT,
                status TEXT NOT NULL,
                applied_at TEXT,
                rolled_back_at TEXT,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_dev_edits_source ON dev_edits(source_path);
            CREATE TABLE IF NOT EXISTS dev_test_runs (
                id TEXT PRIMARY KEY,
                command TEXT NOT NULL,
                exit_code INTEGER,
                timed_out INTEGER NOT NULL DEFAULT 0,
                output_excerpt TEXT,
                passed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_dev_test_runs_created ON dev_test_runs(created_at);
            """
        )
        conn.commit()

    def save_inspection(self, inspection_id, scope, item_count, result):
        conn = self._conn()
        conn.execute(
            """INSERT INTO dev_inspections (id, scope, item_count, result, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (inspection_id, scope, item_count, json.dumps(result), utc_now_iso()),
        )
        conn.commit()

    def list_inspections(self, limit=50):
        conn = self._conn()
        rows = conn.execute(
            "SELECT * FROM dev_inspections ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            d["result"] = json.loads(d["result"])
            out.append(d)
        return out

    def save_backup(self, backup_id, source_path, backup_path, sha256=None):
        conn = self._conn()
        conn.execute(
            """INSERT OR REPLACE INTO dev_backups
               (id, source_path, backup_path, sha256, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (backup_id, source_path, backup_path, sha256, utc_now_iso()),
        )
        conn.commit()

    def get_backup(self, backup_id):
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM dev_backups WHERE id = ?", (backup_id,)
        ).fetchone()
        if row is None:
            return None
        return dict(row)

    def save_edit(self, edit_id, source_path, backup_id, unified_diff, status):
        conn = self._conn()
        conn.execute(
            """INSERT OR REPLACE INTO dev_edits
               (id, source_path, backup_id, unified_diff, status, applied_at, rolled_back_at, created_at)
               VALUES (?, ?, ?, ?, ?, NULL, NULL, ?)""",
            (edit_id, source_path, backup_id, unified_diff, status, utc_now_iso()),
        )
        conn.commit()

    def mark_edit_applied(self, edit_id):
        conn = self._conn()
        conn.execute(
            "UPDATE dev_edits SET applied_at = ?, status = 'applied' WHERE id = ?",
            (utc_now_iso(), edit_id),
        )
        conn.commit()

    def mark_edit_rolled_back(self, edit_id):
        conn = self._conn()
        conn.execute(
            "UPDATE dev_edits SET rolled_back_at = ?, status = 'rolled_back' WHERE id = ?",
            (utc_now_iso(), edit_id),
        )
        conn.commit()

    def get_edit(self, edit_id):
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM dev_edits WHERE id = ?", (edit_id,)
        ).fetchone()
        if row is None:
            return None
        return dict(row)

    def list_edits(self, limit=50, source_path=None):
        conn = self._conn()
        if source_path:
            rows = conn.execute(
                "SELECT * FROM dev_edits WHERE source_path = ? ORDER BY created_at DESC LIMIT ?",
                (source_path, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM dev_edits ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def save_test_run(self, run_id, command, exit_code, timed_out, output_excerpt, passed):
        conn = self._conn()
        conn.execute(
            """INSERT INTO dev_test_runs
               (id, command, exit_code, timed_out, output_excerpt, passed, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (run_id, command, exit_code, int(timed_out), output_excerpt, int(passed), utc_now_iso()),
        )
        conn.commit()

    def close(self):
        conn = getattr(self._local, "conn", None)
        if conn:
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:
                pass
            conn.close()
            self._local.conn = None


class DevStudioService:
    def __init__(self, base_dir, config=None, storage=None, code_intelligence=None, logger=None, event_bus=None):
        self.config = config or load_dev_studio_config(base_dir=base_dir)
        self.config.base_dir = base_dir
        self.config.validate()
        self.base_dir = base_dir
        self.storage = storage or DevStudioStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.code_intelligence = code_intelligence
        self.logger = logger
        self.event_bus = event_bus
        self._lock = threading.RLock()

    def _log(self, level, msg, **ctx):
        if self.logger:
            self.logger.log(level, "dark_dev_studio", msg, context=ctx)

    def _emit(self, topic, payload):
        if self.event_bus:
            try:
                self.event_bus.publish(topic, payload, source="dark_dev_studio")
            except Exception:
                pass

    def close(self):
        if self._owns_storage and self.storage:
            self.storage.close()

    def status(self):
        return {
            "ok": True,
            "phase": "05",
            "display_name": "Dark Dev Studio",
            "config": self.config.to_public_dict(),
            "code_intelligence_available": self.code_intelligence is not None,
            "rollback_enabled": self.config.rollback_enabled,
        }

    # -- Directory & dependency inspection ----------------------------------

    def inspect_directory(self, rel_path=".", limit=None) -> Dict[str, Any]:
        """Inspect a project directory tree: structure, sizes, languages."""
        base = Path(self.base_dir).resolve()
        target = (base / rel_path).resolve() if rel_path else base
        try:
            target.relative_to(base)
        except ValueError:
            return {"ok": False, "error": f"Path '{rel_path}' escapes project root."}
        if not target.exists() or not target.is_dir():
            return {"ok": False, "error": f"Directory '{rel_path}' not found."}
        ignored = {".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache"}
        entries: List[Dict[str, Any]] = []
        for root, dirs, files in os.walk(target):
            dirs[:] = [d for d in dirs if d not in ignored]
            for f in sorted(files):
                p = Path(root) / f
                try:
                    rel = p.resolve().relative_to(base).as_posix()
                except ValueError:
                    continue
                entries.append({
                    "path": rel,
                    "name": p.name,
                    "size_bytes": p.stat().st_size,
                    "modified_at": datetime.fromtimestamp(p.stat().st_mtime, tz=UTC).isoformat(),
                })
                if limit is not None and len(entries) >= limit:
                    break
            if limit is not None and len(entries) >= limit:
                break
        entries = entries[: (limit or self.config.max_files_per_inspection)]
        result = {
            "scope": rel_path,
            "directory": rel_path,
            "file_count": len(entries),
            "entries": entries,
            "ignored_dirs": sorted(ignored),
        }
        insp_id = "insp_" + uuid.uuid4().hex[:12]
        self.storage.save_inspection(insp_id, "directory", len(entries), result)
        self._log("INFO", "directory_inspected", scope=rel_path, file_count=len(entries))
        return {"ok": True, "inspection_id": insp_id, "result": result}

    def inspect_dependencies(self) -> Dict[str, Any]:
        """Inspect Python import dependencies across the project."""
        if self.code_intelligence is None:
            return {"ok": False, "error": "Code Intelligence service is not available."}
        deps = self.code_intelligence.inspect_dependencies()
        result = {"scope": "dependencies", "dependencies": deps}
        insp_id = "insp_" + uuid.uuid4().hex[:12]
        self.storage.save_inspection(insp_id, "dependencies", len(deps.get("external_imports", {})), result)
        self._log("INFO", "dependencies_inspected", external_count=len(deps.get("external_imports", {})))
        return {"ok": True, "inspection_id": insp_id, "result": result}

    def list_inspections(self, limit=50):
        return self.storage.list_inspections(limit=limit)

    # -- Backup & diff before edits ----------------------------------------

    def backup_file(self, rel_path: str) -> Dict[str, Any]:
        """Create a timestamped backup of a file before any edit."""
        source = Path(self.base_dir) / rel_path
        if not source.exists() or not source.is_file():
            return {"ok": False, "error": f"File '{rel_path}' not found."}
        backup_dir = Path(self.base_dir) / "data" / "dev_studio_backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        safe = rel_path.replace("/", "__").replace("\\", "__")
        backup_path = backup_dir / f"{safe}.{ts}.bak"
        shutil.copy2(source, backup_path)
        import hashlib
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        backup_id = "bkp_" + uuid.uuid4().hex[:12]
        self.storage.save_backup(backup_id, rel_path, str(backup_path), sha256=digest)
        self._log("INFO", "file_backed_up", source=rel_path, backup=backup_id)
        return {
            "ok": True,
            "backup_id": backup_id,
            "source_path": rel_path,
            "backup_path": str(backup_path),
            "sha256": digest,
        }

    def compute_diff(self, rel_path: str, new_content: str) -> Dict[str, Any]:
        """Compute a unified diff between current file content and proposed content."""
        import difflib
        source = Path(self.base_dir) / rel_path
        if not source.exists() or not source.is_file():
            return {"ok": False, "error": f"File '{rel_path}' not found."}
        original = source.read_text(encoding="utf-8", errors="replace")
        if original == new_content:
            return {"ok": True, "diff": "", "changed": False, "message": "No changes."}
        diff = "".join(
            difflib.unified_diff(
                original.splitlines(keepends=True),
                new_content.splitlines(keepends=True),
                fromfile=f"a/{rel_path}",
                tofile=f"b/{rel_path}",
                n=self.config.diff_context_lines,
            )
        )
        return {
            "ok": True,
            "diff": diff,
            "changed": True,
            "lines_added": sum(1 for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++")),
            "lines_removed": sum(1 for line in diff.splitlines() if line.startswith("-") and not line.startswith("---")),
        }

    def propose_edit(self, rel_path: str, new_content: str, rationale: str = "") -> Dict[str, Any]:
        """Backup file, compute diff, and record a proposed edit (no file modification yet)."""
        if self.config.require_backup_before_edit:
            bkp = self.backup_file(rel_path)
            if not bkp["ok"]:
                return bkp
            backup_id = bkp["backup_id"]
        else:
            backup_id = None
        diff_result = self.compute_diff(rel_path, new_content)
        if not diff_result["ok"]:
            return diff_result
        edit_id = "edit_" + uuid.uuid4().hex[:12]
        self.storage.save_edit(
            edit_id,
            rel_path,
            backup_id,
            diff_result["diff"],
            status="proposed",
        )
        self._log("INFO", "edit_proposed", source=rel_path, edit_id=edit_id, changed=diff_result["changed"])
        return {
            "ok": True,
            "edit_id": edit_id,
            "source_path": rel_path,
            "backup_id": backup_id,
            "changed": diff_result["changed"],
            "diff": diff_result["diff"],
            "lines_added": diff_result["lines_added"],
            "lines_removed": diff_result["lines_removed"],
            "rationale": rationale,
        }

    def apply_edit(self, edit_id: str, actor: str = "operator") -> Dict[str, Any]:
        """Apply a proposed edit: write new content, mark edit applied, run tests if configured."""
        edit = self.storage.get_edit(edit_id)
        if edit is None:
            return {"ok": False, "error": f"Edit {edit_id} not found."}
        if edit["status"] != "proposed":
            return {"ok": False, "error": f"Edit {edit_id} is '{edit['status']}' and cannot be applied."}
        source = Path(self.base_dir) / edit["source_path"]
        if not source.exists():
            return {"ok": False, "error": f"Target file '{edit['source_path']}' no longer exists."}
        # We don't store proposed content separately; re-derive from diff is not safe.
        # Instead require callers to supply new_content via apply_edit_with_content.
        return {"ok": False, "error": "Use apply_edit_with_content(edit_id, new_content, actor) to apply."}

    def apply_edit_with_content(self, edit_id: str, new_content: str, actor: str = "operator") -> Dict[str, Any]:
        """Apply a proposed edit with explicit new content (backup-first)."""
        edit = self.storage.get_edit(edit_id)
        if edit is None:
            return {"ok": False, "error": f"Edit {edit_id} not found."}
        if edit["status"] != "proposed":
            return {"ok": False, "error": f"Edit {edit_id} is '{edit['status']}' and cannot be applied."}
        source = Path(self.base_dir) / edit["source_path"]
        if not source.exists():
            return {"ok": False, "error": f"Target file '{edit['source_path']}' no longer exists."}
        # Re-verify backup hash matches current file before writing (prevent overwrite of changed file)
        bkp_id = edit.get("backup_id")
        if bkp_id:
            bkp = self.storage.get_backup(bkp_id)
            if bkp and bkp.get("sha256"):
                import hashlib
                current_digest = hashlib.sha256(source.read_bytes()).hexdigest()
                if current_digest != bkp["sha256"]:
                    return {
                        "ok": False,
                        "error": "File changed since backup/proposal was created; aborting to prevent overwrite.",
                    }
        try:
            source.write_text(new_content, encoding="utf-8")
            self.storage.mark_edit_applied(edit_id)
            self._log("INFO", "edit_applied", source=edit["source_path"], edit_id=edit_id, actor=actor)
            self._emit("dev_studio.edit_applied", {"edit_id": edit_id, "source_path": edit["source_path"]})
            return {"ok": True, "edit_id": edit_id, "source_path": edit["source_path"], "status": "applied", "actor": actor}
        except OSError as exc:
            return {"ok": False, "error": f"Failed to write file: {exc}"}

    def rollback_edit(self, edit_id: str, actor: str = "operator") -> Dict[str, Any]:
        """Rollback a previously applied edit by restoring the backup."""
        if not self.config.rollback_enabled:
            return {"ok": False, "error": "Rollback is disabled in configuration."}
        edit = self.storage.get_edit(edit_id)
        if edit is None:
            return {"ok": False, "error": f"Edit {edit_id} not found."}
        if edit["status"] not in ("applied", "proposed"):
            return {"ok": False, "error": f"Edit {edit_id} is '{edit['status']}' and cannot be rolled back."}
        bkp_id = edit.get("backup_id")
        source = Path(self.base_dir) / edit["source_path"]
        if bkp_id:
            bkp = self.storage.get_backup(bkp_id)
            if bkp and Path(bkp["backup_path"]).exists():
                shutil.copy2(bkp["backup_path"], source)
            elif source.exists():
                source.unlink()
        else:
            if source.exists():
                source.unlink()
        self.storage.mark_edit_rolled_back(edit_id)
        self._log("INFO", "edit_rolled_back", source=edit["source_path"], edit_id=edit_id, actor=actor)
        self._emit("dev_studio.edit_rolled_back", {"edit_id": edit_id, "source_path": edit["source_path"]})
        return {"ok": True, "edit_id": edit_id, "source_path": edit["source_path"], "status": "rolled_back", "actor": actor}

    def list_edits(self, limit=50, source_path=None):
        return self.storage.list_edits(limit=limit, source_path=source_path)

    def get_edit(self, edit_id: str):
        return self.storage.get_edit(edit_id)

    def get_backup(self, backup_id: str):
        return self.storage.get_backup(backup_id)

    # -- Test runner integration -------------------------------------------

    def run_tests(self, command: Optional[List[str]] = None, approved_by: str = "operator", timeout_s: Optional[int] = None) -> Dict[str, Any]:
        """Run a restricted test command and record results."""
        cmd = command if command else list(self.config.test_runner)
        if not cmd or not isinstance(cmd, list):
            return {"ok": False, "error": "Test command must be a non-empty list of arguments."}
        cap = float(timeout_s or self.config.test_command_timeout_s)
        cap = min(cap, float(self.config.test_command_timeout_s))
        safe_env = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        run_id = "test_" + uuid.uuid4().hex[:12]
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
            output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[:8000]
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            output = f"Command timed out after {cap:.1f}s. {(exc.stdout or '')}"[:8000]
        except OSError as exc:
            output = f"Execution error: {exc}"
        passed = (not timed_out) and exit_code is not None and exit_code == 0
        self.storage.save_test_run(run_id, " ".join(cmd), exit_code, timed_out, output, passed)
        self._log("INFO", "test_run", command=" ".join(cmd), passed=passed, exit_code=exit_code, timed_out=timed_out)
        return {
            "ok": True,
            "run_id": run_id,
            "command": cmd,
            "approved_by": approved_by,
            "exit_code": exit_code,
            "timed_out": timed_out,
            "passed": passed,
            "output_excerpt": output,
        }

    def list_test_runs(self, limit=50):
        conn = self.storage._conn()
        rows = conn.execute(
            "SELECT * FROM dev_test_runs ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth


class DarkDevStudioModule(BaseModule):
    def __init__(self, config=None, service=None, dependencies=None):
        super().__init__(
            ModuleDescriptor(
                name="dark_dev_studio",
                display_name="Dark Dev Studio",
                category="development",
                description="Extends Code Intelligence with directory/dependency inspection, backup-first git-style diff before edits, rollback support, and restricted test runner integration.",
                phase="05",
                implemented=True,
                dependencies=("structured_logger", "event_bus"),
                critical=False,
            )
        )
        self._config = config
        self._service = service
        self._owns_service = service is None
        self._dependencies = dependencies
        self._active = False

    @property
    def service(self):
        return self._service

    def start(self):
        if self._service is None:
            cfg = self._config or load_dev_studio_config(self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = DevStudioService(
                base_dir=self.context.config.base_dir,
                config=cfg,
                code_intelligence=deps.get("code_intelligence"),
                logger=self.context.logger,
                event_bus=self.context.event_bus,
            )
            self._owns_service = True
        self._active = True

    def stop(self):
        self._active = False
        if self._service is not None and self._owns_service:
            self._service.close()
            self._service = None

    def health_check(self):
        if not self._active or self._service is None:
            return ModuleHealth(healthy=False, message="inactive")
        try:
            st = self._service.status()
            return ModuleHealth(healthy=bool(st.get("ok")), message="operational", details=st)
        except Exception as exc:
            return ModuleHealth(healthy=False, message=f"status error: {type(exc).__name__}")

    def status_details(self):
        return self._service.status() if self._service is not None else {}
