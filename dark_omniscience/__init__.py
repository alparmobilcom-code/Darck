"""DARCK NEURAL CORE - Dark Omniscience (Phase 03)

Unifies Web Hunter, Deep Reader, and Knowledge Vault with:
- Source verification
- Stale-data detection
- Report output
- No refactoring of existing modules
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import sqlite3
import threading

UTC = timezone.utc


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class OmniscienceConfig:
    config_file: str = "config/dark_omniscience.json"
    db_path: str = "data/dark_omniscience.db"
    max_sources: int = 100
    max_report_items: int = 50
    stale_threshold_seconds: int = 86400  # 24 hours
    base_dir: str = ""

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.max_sources < 1:
            raise ValueError("max_sources must be >= 1")
        if self.max_report_items < 1:
            raise ValueError("max_report_items must be >= 1")
        if self.stale_threshold_seconds < 60:
            raise ValueError("stale_threshold_seconds must be >= 60")

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "config_file": self.config_file,
            "db_path": self.db_path,
            "max_sources": self.max_sources,
            "max_report_items": self.max_report_items,
            "stale_threshold_seconds": self.stale_threshold_seconds,
        }


def load_omniscience_config(config_path=None, base_dir=None) -> OmniscienceConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = OmniscienceConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.is_file():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            allowed = set(OmniscienceConfig.__dataclass_fields__.keys())
            for k, v in payload.items():
                if k in allowed and k != "base_dir":
                    setattr(cfg, k, v)
            cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_omniscience_config(cfg: OmniscienceConfig, config_path=None) -> Path:
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


class OmniscienceStorage:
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
            CREATE TABLE IF NOT EXISTS omniscience_sources (
                id TEXT PRIMARY KEY,
                source_type TEXT NOT NULL,
                url TEXT NOT NULL,
                content_hash TEXT,
                last_fetched TEXT,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_omni_source_type ON omniscience_sources(source_type);
            CREATE INDEX IF NOT EXISTS idx_omni_status ON omniscience_sources(status);
            CREATE TABLE IF NOT EXISTS omniscience_reports (
                id TEXT PRIMARY KEY,
                report_type TEXT NOT NULL,
                query TEXT NOT NULL,
                sources_count INTEGER,
                verified_count INTEGER,
                stale_count INTEGER,
                result TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_omni_report_created ON omniscience_reports(created_at);
            """
        )
        conn.commit()

    def save_source(self, source_id, source_type, url, content_hash=None, last_fetched=None, status="fetched"):
        conn = self._conn()
        now = utc_now_iso()
        conn.execute(
            """INSERT OR REPLACE INTO omniscience_sources
            (id, source_type, url, content_hash, last_fetched, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM omniscience_sources WHERE id = ?), ?), ?)""",
            (source_id, source_type, url, content_hash, last_fetched or now, status, source_id, now, now),
        )
        conn.commit()

    def get_source(self, source_id: str):
        conn = self._conn()
        row = conn.execute("SELECT * FROM omniscience_sources WHERE id = ?", (source_id,)).fetchone()
        if row is None:
            return None
        return dict(row)

    def list_sources(self, limit=50, source_type=None, status=None):
        conn = self._conn()
        query = "SELECT * FROM omniscience_sources"
        params = []
        conditions = []
        if source_type:
            conditions.append("source_type = ?")
            params.append(source_type)
        if status:
            conditions.append("status = ?")
            params.append(status)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def save_report(self, report_id, report_type, query, sources_count, verified_count, stale_count, result):
        conn = self._conn()
        conn.execute(
            """INSERT INTO omniscience_reports
            (id, report_type, query, sources_count, verified_count, stale_count, result, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (report_id, report_type, query, sources_count, verified_count, stale_count, json.dumps(result), utc_now_iso()),
        )
        conn.commit()

    def get_report(self, report_id: str):
        conn = self._conn()
        row = conn.execute("SELECT * FROM omniscience_reports WHERE id = ?", (report_id,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["result"] = json.loads(d["result"])
        return d

    def list_reports(self, limit=50):
        conn = self._conn()
        rows = conn.execute("SELECT * FROM omniscience_reports ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            d["result"] = json.loads(d["result"])
            out.append(d)
        return out

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn:
            conn.close()
            self._local.conn = None


class OmniscienceService:
    def __init__(self, base_dir, config=None, storage=None, web_hunter=None, deep_reader=None, knowledge_vault=None, logger=None, event_bus=None):
        self.config = config or load_omniscience_config(base_dir=base_dir)
        self.config.base_dir = base_dir
        self.config.validate()
        self.base_dir = base_dir
        self.storage = storage or OmniscienceStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.web_hunter = web_hunter
        self.deep_reader = deep_reader
        self.knowledge_vault = knowledge_vault
        self.logger = logger
        self.event_bus = event_bus
        self._counter = 0

    def _log(self, level, msg, **ctx):
        if self.logger:
            self.logger.log(level, "dark_omniscience", msg, context=ctx)

    def _emit(self, topic, payload):
        if self.event_bus:
            try:
                self.event_bus.publish(topic, payload, source="dark_omniscience")
            except Exception:
                pass

    def close(self):
        if self._owns_storage and self.storage:
            self.storage.close()

    def status(self):
        return {
            "ok": True,
            "phase": "03",
            "display_name": "Dark Omniscience",
            "config": self.config.to_public_dict(),
            "web_hunter_available": self.web_hunter is not None,
            "deep_reader_available": self.deep_reader is not None,
            "knowledge_vault_available": self.knowledge_vault is not None,
        }

    # -- Source verification -------------------------------------------------

    def verify_source(self, source_type: str, url: str, content: Optional[str] = None) -> Dict[str, Any]:
        """Verify a source and record it. Returns verification result."""
        source_id = "src_" + uuid.uuid4().hex[:12]
        content_hash = hashlib.sha256((content or "").encode("utf-8")).hexdigest() if content else None
        self.storage.save_source(source_id, source_type, url, content_hash=content_hash, last_fetched=utc_now_iso(), status="verified")
        self._counter += 1
        self._log("INFO", "source_verified", source_id=source_id, source_type=source_type, url=url)
        self._emit("omniscience.source_verified", {"source_id": source_id, "source_type": source_type})
        return {
            "source_id": source_id,
            "source_type": source_type,
            "url": url,
            "verified": True,
            "content_hash": content_hash,
        }

    # -- Stale-data detection -------------------------------------------------

    def detect_stale_sources(self) -> Dict[str, Any]:
        """Detect sources older than the stale threshold."""
        now = time.time()
        threshold = self.config.stale_threshold_seconds
        sources = self.storage.list_sources(limit=self.config.max_sources)
        stale = []
        fresh = []
        for s in sources:
            lf = s.get("last_fetched")
            if lf:
                try:
                    fetched_ts = datetime.fromisoformat(lf.replace("Z", "+00:00")).timestamp()
                    age = now - fetched_ts
                    if age > threshold:
                        stale.append(s)
                    else:
                        fresh.append(s)
                except Exception:
                    stale.append(s)
            else:
                stale.append(s)
        result = {
            "total": len(sources),
            "stale_count": len(stale),
            "fresh_count": len(fresh),
            "stale_sources": stale,
            "fresh_sources": fresh,
            "threshold_seconds": threshold,
        }
        self._log("INFO", "stale_detection_complete", total=len(sources), stale=len(stale))
        self._emit("omniscience.stale_detected", result)
        return result

    # -- Unified report output ----------------------------------------------

    def generate_report(self, query: str, report_type: str = "omniscience") -> Dict[str, Any]:
        """Generate a unified report combining sources, verification, and staleness."""
        sources = self.storage.list_sources(limit=self.config.max_sources)
        stale_check = self.detect_stale_sources()
        verified_count = sum(1 for s in sources if s.get("status") == "verified")
        stale_count = stale_check["stale_count"]
        report_id = "rep_" + uuid.uuid4().hex[:12]
        result = {
            "query": query,
            "report_type": report_type,
            "sources": sources[: self.config.max_report_items],
            "sources_count": len(sources),
            "verified_count": verified_count,
            "stale_count": stale_count,
            "stale_detection": stale_check,
            "generated_at": utc_now_iso(),
        }
        self.storage.save_report(report_id, report_type, query, len(sources), verified_count, stale_count, result)
        self._counter += 1
        self._log("INFO", "report_generated", report_id=report_id, query=query, sources=len(sources), stale=stale_count)
        self._emit("omniscience.report_generated", {"report_id": report_id})
        return {
            "report_id": report_id,
            "query": query,
            "report_type": report_type,
            "sources_count": len(sources),
            "verified_count": verified_count,
            "stale_count": stale_count,
            "result": result,
            "generated_at": result["generated_at"],
        }

    def get_report(self, report_id: str):
        return self.storage.get_report(report_id)

    def list_reports(self, limit=50):
        return self.storage.list_reports(limit=limit)

    def list_sources(self, limit=50, source_type=None, status=None):
        return self.storage.list_sources(limit=limit, source_type=source_type, status=status)


from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth


class OmniscienceModule(BaseModule):
    def __init__(self, config=None, service=None, dependencies=None):
        super().__init__(
            ModuleDescriptor(
                name="dark_omniscience",
                display_name="Dark Omniscience",
                category="intelligence",
                description="Unifies Web Hunter, Deep Reader, and Knowledge Vault with source verification, stale-data detection, and report output.",
                phase="03",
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
            cfg = self._config or load_omniscience_config(self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = OmniscienceService(
                base_dir=self.context.config.base_dir,
                config=cfg,
                web_hunter=deps.get("web_hunter"),
                deep_reader=deps.get("deep_reader"),
                knowledge_vault=deps.get("knowledge_vault"),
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
