"""
DARCK NEURAL CORE — Vision Intelligence (Phase 16)

Minimal Vision Intelligence module:
- Image upload (stored in workspace directory)
- OCR hook (if pytesseract available)
- Screenshot/chart analysis (via multi-model vision adapter if active)
- Image comparison (basic metadata + hash comparison)
- Result persistence (SQLite)
- Guarded: vision analysis only reported when a vision-capable adapter is active

No refactoring of existing modules. Wired into core/engine.py.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import sqlite3
import threading

UTC = timezone.utc


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _ocr_available() -> bool:
    try:
        import pytesseract  # noqa: F401
        return True
    except Exception:
        return False


def run_ocr(image_path: str) -> Optional[str]:
    try:
        import pytesseract
        from PIL import Image
        img = Image.open(image_path)
        return pytesseract.image_to_string(img)
    except Exception:
        return None


@dataclass
class VisionConfig:
    config_file: str = "config/vision_intelligence.json"
    workspace_dir: str = "data/vision_workspace"
    db_path: str = "data/vision_intelligence.db"
    max_image_bytes: int = 10 * 1024 * 1024
    allowed_extensions: tuple = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tiff")
    base_dir: str = ""

    def resolved_workspace_dir(self) -> Path:
        p = Path(self.workspace_dir)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.max_image_bytes < 1024:
            raise ValueError("max_image_bytes must be >= 1024")
        if not self.allowed_extensions:
            raise ValueError("allowed_extensions must not be empty")

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "config_file": self.config_file,
            "workspace_dir": self.workspace_dir,
            "db_path": self.db_path,
            "max_image_bytes": self.max_image_bytes,
            "allowed_extensions": list(self.allowed_extensions),
            "ocr_available": _ocr_available(),
        }


def load_vision_config(config_path=None, base_dir=None) -> VisionConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = VisionConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.is_file():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            allowed = set(VisionConfig.__dataclass_fields__.keys())
            for key, value in payload.items():
                if key in allowed and key != "base_dir":
                    setattr(cfg, key, value)
            cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_vision_config(cfg: VisionConfig, config_path=None) -> Path:
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


class VisionStorage:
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
            CREATE TABLE IF NOT EXISTS vision_results (
                id TEXT PRIMARY KEY,
                image_path TEXT NOT NULL,
                image_hash TEXT,
                analysis_type TEXT NOT NULL,
                result TEXT NOT NULL,
                ocr_text TEXT,
                model_used TEXT,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_vision_created ON vision_results(created_at);
            CREATE INDEX IF NOT EXISTS idx_vision_type ON vision_results(analysis_type);
        """)
        conn.commit()

    def save_result(self, result_id, image_path, image_hash, analysis_type, result, ocr_text=None, model_used=None):
        conn = self._conn()
        conn.execute(
            """INSERT INTO vision_results (id, image_path, image_hash, analysis_type, result, ocr_text, model_used, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (result_id, image_path, image_hash, analysis_type, json.dumps(result), ocr_text, model_used, utc_now_iso()),
        )
        conn.commit()

    def get_result(self, result_id):
        conn = self._conn()
        row = conn.execute("SELECT * FROM vision_results WHERE id = ?", (result_id,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["result"] = json.loads(d["result"])
        return d

    def list_results(self, limit=50, analysis_type=None):
        conn = self._conn()
        if analysis_type:
            rows = conn.execute(
                "SELECT * FROM vision_results WHERE analysis_type = ? ORDER BY created_at DESC LIMIT ?",
                (analysis_type, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM vision_results ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            d["result"] = json.loads(d["result"])
            out.append(d)
        return out

    def close(self):
        conn = getattr(self._local, "conn", None)
        if conn:
            conn.close()
            self._local.conn = None


class VisionService:
    def __init__(self, base_dir, config=None, storage=None, multi_model=None, logger=None, event_bus=None):
        self.config = config or load_vision_config(base_dir=base_dir)
        self.config.base_dir = base_dir
        self.config.validate()
        self.base_dir = base_dir
        self.workspace_dir = self.config.resolved_workspace_dir()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.storage = storage or VisionStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.multi_model = multi_model
        self.logger = logger
        self.event_bus = event_bus
        self._counter = 0

    def _log(self, level, msg, **ctx):
        if self.logger:
            self.logger.log(level, "vision_intelligence", msg, context=ctx)

    def _emit(self, topic, payload):
        if self.event_bus:
            try:
                self.event_bus.publish(topic, payload, source="vision_intelligence")
            except Exception:
                pass

    def close(self):
        if self._owns_storage and self.storage:
            self.storage.close()

    def status(self):
        return {
            "ok": True,
            "phase": "16",
            "display_name": "Vision Intelligence",
            "ocr_available": _ocr_available(),
            "vision_adapter_active": self._vision_adapter_active(),
            "workspace_dir": str(self.workspace_dir),
            "config": self.config.to_public_dict(),
        }

    def _vision_adapter_active(self) -> bool:
        if self.multi_model is None:
            return False
        try:
            st = self.multi_model.status()
            return st.get("ok", False) and st.get("default_vision_model") is not None
        except Exception:
            return False

    def upload_image(self, source_path, filename=None):
        src = Path(source_path)
        if not src.is_file():
            return {"ok": False, "error": f"File not found: {source_path}"}
        size = src.stat().st_size
        if size > self.config.max_image_bytes:
            return {"ok": False, "error": f"Image too large ({size} bytes, max {self.config.max_image_bytes})"}
        ext = src.suffix.lower()
        if ext not in self.config.allowed_extensions:
            return {"ok": False, "error": f"Unsupported extension: {ext}"}
        name = filename or src.name
        dest = self.workspace_dir / name
        if dest.exists():
            stem = dest.stem
            suffix = dest.suffix
            i = 1
            while dest.exists():
                dest = self.workspace_dir / f"{stem}_{i}{suffix}"
                i += 1
        shutil.copy2(str(src), str(dest))
        h = hashlib.sha256(dest.read_bytes()).hexdigest()
        self._log("INFO", "image_uploaded", path=str(dest), hash=h)
        self._emit("vision.image_uploaded", {"path": str(dest), "hash": h})
        return {"ok": True, "stored_path": str(dest), "image_hash": h, "size_bytes": size}

    def ocr_image(self, image_path):
        text = run_ocr(image_path)
        if text is None:
            return {"ok": False, "error": "OCR not available (pytesseract not installed or failed)", "ocr_text": None}
        return {"ok": True, "ocr_text": text}

    def analyze_image(self, image_path, question="Describe this image.", actor="operator"):
        if not self._vision_adapter_active():
            return {
                "ok": False,
                "error": "Vision analysis unavailable: no vision-capable model adapter is active.",
                "guarded": True,
            }
        try:
            result = self.multi_model.route(
                messages=[{"role": "user", "content": question}],
                modality="vision",
            )
        except Exception as exc:
            result = {"ok": False, "error": str(exc)}
        self._counter += 1
        rid = f"vis_{self._counter}"
        img_hash = None
        p = Path(image_path)
        if p.is_file():
            img_hash = hashlib.sha256(p.read_bytes()).hexdigest()
        self.storage.save_result(
            rid, str(image_path), img_hash, "analysis", result,
            ocr_text=None, model_used=result.get("model") if isinstance(result, dict) else None,
        )
        self._log("INFO", "image_analyzed", result_id=rid)
        self._emit("vision.image_analyzed", {"result_id": rid})
        return {"ok": True, "result_id": rid, "analysis": result}

    def compare_images(self, path_a, path_b):
        a = Path(path_a)
        b = Path(path_b)
        if not a.is_file() or not b.is_file():
            return {"ok": False, "error": "One or both images not found."}
        hash_a = hashlib.sha256(a.read_bytes()).hexdigest()
        hash_b = hashlib.sha256(b.read_bytes()).hexdigest()
        size_a = a.stat().st_size
        size_b = b.stat().st_size
        result = {
            "identical": hash_a == hash_b,
            "hash_a": hash_a,
            "hash_b": hash_b,
            "size_a": size_a,
            "size_b": size_b,
            "size_diff": abs(size_a - size_b),
        }
        self._counter += 1
        rid = f"cmp_{self._counter}"
        self.storage.save_result(rid, f"{path_a}|{path_b}", None, "comparison", result)
        return {"ok": True, "result_id": rid, "comparison": result}

    def get_result(self, result_id):
        return self.storage.get_result(result_id)

    def list_results(self, limit=50, analysis_type=None):
        return self.storage.list_results(limit=limit, analysis_type=analysis_type)


from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth


class VisionIntelligenceModule(BaseModule):
    def __init__(self, config=None, service=None, dependencies=None):
        super().__init__(ModuleDescriptor(
            name="vision_intelligence",
            display_name="Vision Intelligence",
            category="perception",
            description="Image upload, OCR, screenshot/chart analysis, image comparison, result persistence. Guarded: analysis only when vision-capable adapter is active.",
            phase="16",
            implemented=True,
            dependencies=("structured_logger", "event_bus", "multi_model_intelligence"),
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
            cfg = self._config or load_vision_config(self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = VisionService(
                base_dir=self.context.config.base_dir,
                config=cfg,
                multi_model=deps.get("multi_model"),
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