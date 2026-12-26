"""DARCK NEURAL CORE - Dark Digital Twin (Phase 07-08)

Read-only status and dependency snapshot for system components.
Memory-bounded for Windows with 4 GB RAM. No writes to external
systems; all snapshots are point-in-time, read-only captures.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import sqlite3

from core.event_bus import EventBus
from core.logging_system import StructuredLogger

from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth


UTC = timezone.utc


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _validate_non_empty_string(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")
    return value.strip()


@dataclass
class TwinConfig:
    config_file: str = "config/dark_digital_twin.json"
    db_path: str = "data/dark_digital_twin.db"
    max_snapshots: int = 500
    max_dependencies_per_snapshot: int = 500
    read_only: bool = True
    snapshot_ttl_seconds: int = 86400
    memory_limit_mb: int = 4096
    base_dir: str = ""

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.max_snapshots < 1 or self.max_snapshots > 10000:
            raise ValueError("max_snapshots must be between 1 and 10000.")
        if self.max_dependencies_per_snapshot < 1 or self.max_dependencies_per_snapshot > 10000:
            raise ValueError("max_dependencies_per_snapshot must be between 1 and 10000.")
        if self.snapshot_ttl_seconds < 60:
            raise ValueError("snapshot_ttl_seconds must be >= 60.")
        if self.memory_limit_mb < 512 or self.memory_limit_mb > 32768:
            raise ValueError("memory_limit_mb must be between 512 and 32768.")

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "config_file": self.config_file,
            "db_path": self.db_path,
            "max_snapshots": self.max_snapshots,
            "max_dependencies_per_snapshot": self.max_dependencies_per_snapshot,
            "read_only": self.read_only,
            "snapshot_ttl_seconds": self.snapshot_ttl_seconds,
            "memory_limit_mb": self.memory_limit_mb,
        }


def load_twin_config(config_path=None, base_dir=None) -> TwinConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = TwinConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.is_file():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            allowed = set(TwinConfig.__dataclass_fields__.keys())
            for key, value in payload.items():
                if key in allowed and key != "base_dir":
                    setattr(cfg, key, value)
            cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_twin_config(cfg: TwinConfig, config_path=None) -> Path:
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


class TwinStorage:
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
            conn.execute("PRAGMA busy_timeout=5000")
            self._local.conn = conn
        return self._local.conn

    def _init_schema(self) -> None:
        conn = self._conn()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS twin_snapshots (
                id TEXT PRIMARY KEY,
                snapshot_id TEXT NOT NULL UNIQUE,
                target TEXT NOT NULL,
                target_type TEXT NOT NULL,
                status TEXT NOT NULL,
                snapshot_data TEXT NOT NULL DEFAULT '{}',
                dependencies TEXT NOT NULL DEFAULT '[]',
                dependency_count INTEGER NOT NULL DEFAULT 0,
                memory_estimate_bytes INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                expires_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_twin_snapshots_target ON twin_snapshots(target);
            CREATE INDEX IF NOT EXISTS idx_twin_snapshots_created ON twin_snapshots(created_at);

            CREATE TABLE IF NOT EXISTS twin_dependency_entries (
                id TEXT PRIMARY KEY,
                snapshot_id TEXT NOT NULL,
                name TEXT NOT NULL,
                type TEXT NOT NULL,
                status TEXT NOT NULL,
                version TEXT,
                details TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_twin_dep_snapshot ON twin_dependency_entries(snapshot_id);
            """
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

    # -- Snapshots ------------------------------------------------------------

    def save_snapshot(self, snapshot):
        conn = self._conn()
        now = utc_now_iso()
        expires = None
        if snapshot.ttl_seconds and snapshot.ttl_seconds > 0:
            from datetime import datetime as _dt, timezone as _tz
            expires_dt = _dt.now(_tz.utc).timestamp() + snapshot.ttl_seconds
            expires = _dt.fromtimestamp(expires_dt, tz=_tz.utc).isoformat()
        conn.execute(
            """INSERT OR REPLACE INTO twin_snapshots
            (id, snapshot_id, target, target_type, status, snapshot_data,
             dependencies, dependency_count, memory_estimate_bytes, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                snapshot.snapshot_id,
                snapshot.snapshot_id,
                snapshot.target,
                snapshot.target_type,
                snapshot.status,
                json.dumps(snapshot.snapshot_data),
                json.dumps(snapshot.dependencies),
                snapshot.dependency_count,
                snapshot.memory_estimate_bytes,
                now,
                expires,
            ),
        )
        conn.commit()

    def get_snapshot(self, snapshot_id: str):
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM twin_snapshots WHERE snapshot_id = ?", (snapshot_id,)
        ).fetchone()
        if row is None:
            return None
        return {
            "snapshot_id": row["snapshot_id"],
            "target": row["target"],
            "target_type": row["target_type"],
            "status": row["status"],
            "snapshot_data": json.loads(row["snapshot_data"] or "{}"),
            "dependencies": json.loads(row["dependencies"] or "[]"),
            "dependency_count": row["dependency_count"],
            "memory_estimate_bytes": row["memory_estimate_bytes"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
        }

    def list_snapshots(self, limit=50, target=None):
        conn = self._conn()
        if target:
            rows = conn.execute(
                "SELECT * FROM twin_snapshots WHERE target = ? ORDER BY created_at DESC LIMIT ?",
                (target, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM twin_snapshots ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                "snapshot_id": r["snapshot_id"],
                "target": r["target"],
                "target_type": r["target_type"],
                "status": r["status"],
                "dependency_count": r["dependency_count"],
                "memory_estimate_bytes": r["memory_estimate_bytes"],
                "created_at": r["created_at"],
                "expires_at": r["expires_at"],
            }
            for r in rows
        ]

    def count_snapshots(self) -> int:
        conn = self._conn()
        row = conn.execute("SELECT COUNT(*) AS n FROM twin_snapshots").fetchone()
        return row["n"]

    def cleanup_stale(self, ttl_seconds: int) -> int:
        conn = self._conn()
        from datetime import datetime as _dt, timezone as _tz
        cutoff_dt = _dt.now(_tz.utc).timestamp() - ttl_seconds
        cutoff_iso = _dt.fromtimestamp(cutoff_dt, tz=_tz.utc).isoformat()
        rows = conn.execute(
            "SELECT snapshot_id FROM twin_snapshots WHERE created_at < ?", (cutoff_iso,)
        ).fetchall()
        count = len(rows)
        for row in rows:
            conn.execute(
                "DELETE FROM twin_dependency_entries WHERE snapshot_id = ?", (row["snapshot_id"],)
            )
            conn.execute("DELETE FROM twin_snapshots WHERE snapshot_id = ?", (row["snapshot_id"],))
        conn.commit()
        return count

    # -- Dependency entries ---------------------------------------------------

    def save_dependency_entry(self, entry):
        conn = self._conn()
        conn.execute(
            """INSERT INTO twin_dependency_entries
            (id, snapshot_id, name, type, status, version, details, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                entry.entry_id,
                entry.snapshot_id,
                entry.name,
                entry.type,
                entry.status,
                entry.version,
                json.dumps(entry.details),
                utc_now_iso(),
            ),
        )
        conn.commit()

    def list_dependencies(self, snapshot_id: str, limit=50):
        conn = self._conn()
        rows = conn.execute(
            "SELECT * FROM twin_dependency_entries WHERE snapshot_id = ? ORDER BY created_at ASC LIMIT ?",
            (snapshot_id, limit),
        ).fetchall()
        return [
            {
                "entry_id": r["id"],
                "name": r["name"],
                "type": r["type"],
                "status": r["status"],
                "version": r["version"],
                "details": json.loads(r["details"] or "{}"),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def stats(self) -> Dict[str, Any]:
        conn = self._conn()
        snapshots = conn.execute("SELECT COUNT(*) AS n FROM twin_snapshots").fetchone()["n"]
        deps = conn.execute("SELECT COUNT(*) AS n FROM twin_dependency_entries").fetchone()["n"]
        return {"snapshots": snapshots, "dependency_entries": deps}


@dataclass
class TwinSnapshot:
    snapshot_id: str
    target: str
    target_type: str
    status: str
    snapshot_data: Dict[str, Any] = field(default_factory=dict)
    dependencies: List[Dict[str, Any]] = field(default_factory=list)
    dependency_count: int = 0
    memory_estimate_bytes: int = 0
    ttl_seconds: Optional[int] = None
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DependencyEntry:
    entry_id: str
    snapshot_id: str
    name: str
    type: str
    status: str
    version: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class TwinService:
    def __init__(
        self,
        base_dir,
        config=None,
        storage=None,
        engine=None,
        logger=None,
        event_bus=None,
    ):
        self.config = config or load_twin_config(base_dir=base_dir)
        self.config.base_dir = base_dir
        self.config.validate()
        self.base_dir = base_dir
        self.storage = storage or TwinStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.engine = engine
        self.logger = logger
        self.event_bus = event_bus
        self._lock = threading.RLock()

    def _log(self, level, msg, **ctx):
        if self.logger:
            self.logger.log(level, "dark_digital_twin", msg, context=ctx)

    def _emit(self, topic, payload):
        if self.event_bus:
            try:
                self.event_bus.publish(topic, payload, source="dark_digital_twin")
            except Exception:
                pass

    def close(self):
        if self._owns_storage and self.storage:
            self.storage.close()

    def status(self):
        return {
            "ok": True,
            "phase": "07-08",
            "display_name": "Dark Digital Twin",
            "config": self.config.to_public_dict(),
            "read_only": self.config.read_only,
            "engine_available": self.engine is not None,
            "stats": self.storage.stats(),
        }

    # -- Read-only snapshot capture ------------------------------------------

    def capture_snapshot(
        self,
        target: str,
        target_type: str = "module",
        ttl_seconds: Optional[int] = None,
        actor: str = "operator",
    ) -> Dict[str, Any]:
        """Capture a read-only status and dependency snapshot of a target.
        No writes to external systems; all data is point-in-time capture only.
        """
        if not self.config.read_only:
            return {"ok": False, "error": "Digital twin is configured as read-only-only; capture blocked."}
        target = _validate_non_empty_string(target, "target")
        target_type = str(target_type or "module")
        ttl = ttl_seconds if ttl_seconds is not None else self.config.snapshot_ttl_seconds

        if self.storage.count_snapshots() >= self.config.max_snapshots:
            return {
                "ok": False,
                "error": f"Snapshot limit reached ({self.config.max_snapshots}).",
            }

        # Gather read-only status from the engine if available.
        snapshot_data: Dict[str, Any] = {}
        dependencies: List[Dict[str, Any]] = []

        if self.engine is not None:
            try:
                st = self.engine.status() if hasattr(self.engine, "status") else {}
                snapshot_data["engine_status"] = st
            except Exception as exc:  # pragma: no cover - defensive
                snapshot_data["engine_status_error"] = str(exc)

        snapshot_data["captured_at"] = utc_now_iso()
        snapshot_data["captured_by"] = actor

        # Estimate memory footprint (rough, for 4 GB RAM awareness).
        payload_bytes = len(
            json.dumps({"snapshot_data": snapshot_data, "dependencies": dependencies}, ensure_ascii=False).encode("utf-8")
        )

        snapshot = TwinSnapshot(
            snapshot_id="twin_" + uuid.uuid4().hex[:12],
            target=target,
            target_type=target_type,
            status="captured",
            snapshot_data=snapshot_data,
            dependencies=dependencies,
            dependency_count=len(dependencies),
            memory_estimate_bytes=payload_bytes,
            ttl_seconds=ttl,
        )
        self.storage.save_snapshot(snapshot)
        self._log("INFO", "snapshot_captured", snapshot_id=snapshot.snapshot_id, target=target, actor=actor)
        self._emit(
            "twin.snapshot_captured",
            {"snapshot_id": snapshot.snapshot_id, "target": target},
        )
        return {"ok": True, "snapshot": snapshot.to_dict()}

    def get_snapshot(self, snapshot_id: str) -> Dict[str, Any]:
        s = self.storage.get_snapshot(snapshot_id)
        if s is None:
            return {"ok": False, "error": f"Snapshot {snapshot_id} not found."}
        return {"ok": True, "snapshot": s}

    def list_snapshots(self, limit=50, target=None):
        return {
            "ok": True,
            "snapshots": self.storage.list_snapshots(limit=limit, target=target),
        }

    def add_dependency(
        self,
        snapshot_id: str,
        name: str,
        dep_type: str,
        status: str,
        version: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        actor: str = "operator",
    ) -> Dict[str, Any]:
        """Add a read-only dependency entry to a snapshot."""
        s = self.storage.get_snapshot(snapshot_id)
        if s is None:
            return {"ok": False, "error": f"Snapshot {snapshot_id} not found."}

        deps = self.storage.list_dependencies(snapshot_id)
        if len(deps) >= self.config.max_dependencies_per_snapshot:
            return {
                "ok": False,
                "error": f"Dependency limit reached ({self.config.max_dependencies_per_snapshot}).",
            }

        entry = DependencyEntry(
            entry_id="dep_" + uuid.uuid4().hex[:12],
            snapshot_id=snapshot_id,
            name=_validate_non_empty_string(name, "name"),
            type=str(dep_type or "unknown"),
            status=str(status or "unknown"),
            version=version,
            details=details or {},
        )
        self.storage.save_dependency_entry(entry)
        # Update dependency count on snapshot.
        conn = self.storage._conn()
        conn.execute(
            "UPDATE twin_snapshots SET dependency_count = dependency_count + 1 WHERE snapshot_id = ?",
            (snapshot_id,),
        )
        conn.commit()
        self._log("INFO", "dependency_added", snapshot_id=snapshot_id, name=name, actor=actor)
        return {"ok": True, "entry": entry.to_dict()}

    def list_dependencies(self, snapshot_id: str, limit=50):
        return {
            "ok": True,
            "dependencies": self.storage.list_dependencies(snapshot_id, limit=limit),
        }

    def cleanup_stale(self) -> Dict[str, Any]:
        removed = self.storage.cleanup_stale(self.config.snapshot_ttl_seconds)
        self._log("INFO", "stale_snapshots_cleaned", removed=removed)
        return {"ok": True, "removed": removed}


from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth


class DarkDigitalTwinModule(BaseModule):
    def __init__(self, config=None, service=None, dependencies=None):
        super().__init__(
            ModuleDescriptor(
                name="dark_digital_twin",
                display_name="Dark Digital Twin",
                category="digital_twin",
                description="Read-only status and dependency snapshot for system components. Memory-bounded for Windows with 4 GB RAM.",
                phase="07-08",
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
            cfg = self._config or load_twin_config(self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = TwinService(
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
