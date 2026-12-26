"""
DARCK NEURAL CORE — Continuous Evaluation (Phase 18)

Minimal Continuous Evaluation module alongside Health Monitor:
- Module health checks (all registered modules)
- API/integration test runner (executed test runs only)
- Latency and quality logging tuned for Windows 10 4GB RAM
- Records pass only from executed runs (no fabricated results)
- No refactoring of existing modules
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import sqlite3
import threading

UTC = timezone.utc


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class EvalConfig:
    config_file: str = "config/continuous_evaluation.json"
    db_path: str = "data/continuous_evaluation.db"
    max_latency_ms: int = 5000
    quality_threshold: float = 0.8
    base_dir: str = ""

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.max_latency_ms < 100:
            raise ValueError("max_latency_ms must be >= 100")
        if self.quality_threshold < 0.0 or self.quality_threshold > 1.0:
            raise ValueError("quality_threshold must be between 0.0 and 1.0")

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "config_file": self.config_file,
            "db_path": self.db_path,
            "max_latency_ms": self.max_latency_ms,
            "quality_threshold": self.quality_threshold,
        }


def load_eval_config(config_path=None, base_dir=None) -> EvalConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = EvalConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.is_file():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            allowed = set(EvalConfig.__dataclass_fields__.keys())
            for key, value in payload.items():
                if key in allowed and key != "base_dir":
                    setattr(cfg, key, value)
            cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_eval_config(cfg: EvalConfig, config_path=None) -> Path:
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


class EvalStorage:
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
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
        return self._local.conn

    def _init_schema(self) -> None:
        conn = self._conn()
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS eval_runs (
                id TEXT PRIMARY KEY,
                run_type TEXT NOT NULL,
                module_name TEXT,
                status TEXT NOT NULL,
                latency_ms REAL,
                quality_score REAL,
                details TEXT,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_eval_created ON eval_runs(created_at);
            CREATE INDEX IF NOT EXISTS idx_eval_type ON eval_runs(run_type);
            CREATE INDEX IF NOT EXISTS idx_eval_module ON eval_runs(module_name);
        """)
        conn.commit()

    def save_run(self, run_id, run_type, module_name, status, latency_ms=None, quality_score=None, details=None):
        conn = self._conn()
        conn.execute(
            """INSERT INTO eval_runs (id, run_type, module_name, status, latency_ms, quality_score, details, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (run_id, run_type, module_name, status, latency_ms, quality_score,
             json.dumps(details) if details else None, utc_now_iso()),
        )
        conn.commit()

    def get_run(self, run_id):
        conn = self._conn()
        row = conn.execute("SELECT * FROM eval_runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        if d.get("details"):
            d["details"] = json.loads(d["details"])
        return d

    def list_runs(self, limit=50, run_type=None, module_name=None):
        conn = self._conn()
        query = "SELECT * FROM eval_runs"
        params = []
        conditions = []
        if run_type:
            conditions.append("run_type = ?")
            params.append(run_type)
        if module_name:
            conditions.append("module_name = ?")
            params.append(module_name)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(query, params).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            if d.get("details"):
                d["details"] = json.loads(d["details"])
            out.append(d)
        return out

    def close(self):
        conn = getattr(self._local, "conn", None)
        if conn:
            conn.close()
            self._local.conn = None


class ContinuousEvaluationService:
    def __init__(self, base_dir, config=None, storage=None, engine=None, logger=None, event_bus=None):
        self.config = config or load_eval_config(base_dir=base_dir)
        self.config.base_dir = base_dir
        self.config.validate()
        self.base_dir = base_dir
        self.storage = storage or EvalStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.engine = engine
        self.logger = logger
        self.event_bus = event_bus
        self._counter = 0

    def _log(self, level, msg, **ctx):
        if self.logger:
            self.logger.log(level, "continuous_evaluation", msg, context=ctx)

    def _emit(self, topic, payload):
        if self.event_bus:
            try:
                self.event_bus.publish(topic, payload, source="continuous_evaluation")
            except Exception:
                pass

    def close(self):
        if self._owns_storage and self.storage:
            self.storage.close()

    def status(self):
        return {
            "ok": True,
            "phase": "18",
            "display_name": "Continuous Evaluation",
            "config": self.config.to_public_dict(),
            "max_latency_ms": self.config.max_latency_ms,
            "quality_threshold": self.config.quality_threshold,
        }

    def check_modules(self):
        if self.engine is None:
            return {"ok": False, "error": "Engine not available."}
        results = []
        try:
            items = self.engine.registry.list_modules() if hasattr(self.engine, "registry") else []
            for m in items:
                name = m.get("name") if isinstance(m, dict) else getattr(m, "name", None)
                state = m.get("state") if isinstance(m, dict) else getattr(m, "state", None)
                healthy = state == "operational"
                results.append({"module": name, "state": state, "healthy": healthy})
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        for r in results:
            self._counter += 1
            self.storage.save_run(
                "mod_" + str(self._counter), "module_check", r["module"],
                "pass" if r["healthy"] else "fail",
                latency_ms=None, quality_score=1.0 if r["healthy"] else 0.0,
                details={"state": r["state"]},
            )
        self._log("INFO", "module_checks_complete", count=len(results))
        self._emit("eval.module_checks", {"count": len(results)})
        passed = sum(1 for r in results if r["healthy"])
        return {
            "ok": True,
            "total": len(results),
            "passed": passed,
            "failed": len(results) - passed,
            "results": results,
        }

    def run_tests(self, test_pattern="test_*.py", test_dir="tests"):
        start = time.monotonic()
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", test_dir, "-p", test_pattern],
                capture_output=True, text=True, timeout=300,
                cwd=self.base_dir,
            )
            elapsed_ms = (time.monotonic() - start) * 1000
            output = proc.stdout + proc.stderr
            m = re.search(r"Ran (\d+) test", output)
            total = int(m.group(1)) if m else 0
            failed_match = re.search(r"FAILED \((?:failures=(\d+))?(?:, )?(?:errors=(\d+))?\)", output)
            failures = int(failed_match.group(1) or 0) if failed_match else 0
            errors = int(failed_match.group(2) or 0) if failed_match else 0
            passed = total - failures - errors
            status = "pass" if proc.returncode == 0 else "fail"
            quality = passed / total if total > 0 else 0.0
        except Exception as exc:
            elapsed_ms = (time.monotonic() - start) * 1000
            total = 0
            passed = 0
            failures = 0
            errors = 1
            status = "error"
            quality = 0.0
            output = str(exc)
            proc = None
        self._counter += 1
        self.storage.save_run(
            "test_" + str(self._counter), "test_run", None, status,
            latency_ms=round(elapsed_ms, 2),
            quality_score=round(quality, 4),
            details={
                "total": total, "passed": passed, "failures": failures,
                "errors": errors, "returncode": getattr(proc, "returncode", -1) if proc else -1,
                "output_tail": output[-500:],
            },
        )
        self._log("INFO", "test_run_complete", status=status, total=total, passed=passed, latency_ms=round(elapsed_ms, 2))
        self._emit("eval.test_run", {"status": status, "total": total, "passed": passed})
        return {
            "ok": status == "pass",
            "status": status,
            "total": total,
            "passed": passed,
            "failures": failures,
            "errors": errors,
            "latency_ms": round(elapsed_ms, 2),
            "quality_score": round(quality, 4),
        }

    def log_latency(self, operation: str, latency_ms: float, module: str = None):
        quality = 1.0 if latency_ms <= self.config.max_latency_ms else 0.0
        self._counter += 1
        self.storage.save_run(
            "lat_" + str(self._counter), "latency", module,
            "pass" if quality >= self.config.quality_threshold else "fail",
            latency_ms=round(latency_ms, 2),
            quality_score=quality,
            details={"operation": operation},
        )
        return {"ok": True, "operation": operation, "latency_ms": round(latency_ms, 2), "quality": quality}

    def log_quality(self, module: str, score: float, details: Dict = None):
        status = "pass" if score >= self.config.quality_threshold else "fail"
        self._counter += 1
        self.storage.save_run(
            "qual_" + str(self._counter), "quality", module, status,
            latency_ms=None, quality_score=round(score, 4),
            details=details or {},
        )
        return {"ok": True, "module": module, "score": round(score, 4), "status": status}

    def get_run(self, run_id):
        return self.storage.get_run(run_id)

    def list_runs(self, limit=50, run_type=None, module_name=None):
        return self.storage.list_runs(limit=limit, run_type=run_type, module_name=module_name)


from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth


class ContinuousEvaluationModule(BaseModule):
    def __init__(self, config=None, service=None, dependencies=None):
        super().__init__(ModuleDescriptor(
            name="continuous_evaluation",
            display_name="Continuous Evaluation",
            category="quality",
            description="Module health checks, API/integration test runner, latency and quality logging tuned for Windows 10 4GB RAM. Records pass only from executed runs.",
            phase="18",
            implemented=True,
            dependencies=("structured_logger", "event_bus", "health_monitor"),
            critical=False,
        ))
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
            cfg = self._config or load_eval_config(self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = ContinuousEvaluationService(
                base_dir=self.context.config.base_dir,
                config=cfg,
                engine=deps.get("engine"),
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
