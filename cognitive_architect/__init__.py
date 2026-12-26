"""DARCK NEURAL CORE - Cognitive Architect (Phase 02)"""

from __future__ import annotations

import json
import os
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
class CognitiveConfig:
    config_file: str = "config/cognitive_architect.json"
    db_path: str = "data/cognitive_architect.db"
    max_plan_steps: int = 20
    max_alternatives: int = 5
    uncertainty_threshold: float = 0.3
    base_dir: str = ""

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.max_plan_steps < 1:
            raise ValueError("max_plan_steps must be >= 1")
        if self.max_alternatives < 1:
            raise ValueError("max_alternatives must be >= 1")
        if self.uncertainty_threshold < 0.0 or self.uncertainty_threshold > 1.0:
            raise ValueError("uncertainty_threshold must be 0-1")

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "config_file": self.config_file,
            "db_path": self.db_path,
            "max_plan_steps": self.max_plan_steps,
            "max_alternatives": self.max_alternatives,
            "uncertainty_threshold": self.uncertainty_threshold,
        }


def load_cognitive_config(config_path=None, base_dir=None) -> CognitiveConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = CognitiveConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.is_file():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            allowed = set(CognitiveConfig.__dataclass_fields__.keys())
            for k, v in payload.items():
                if k in allowed and k != "base_dir":
                    setattr(cfg, k, v)
            cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_cognitive_config(cfg: CognitiveConfig, config_path=None) -> Path:
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


class CognitiveStorage:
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
            """CREATE TABLE IF NOT EXISTS plans (
                id TEXT PRIMARY KEY,
                objective TEXT NOT NULL,
                decomposition TEXT NOT NULL,
                steps TEXT NOT NULL,
                alternatives TEXT NOT NULL,
                decision TEXT,
                uncertainty REAL,
                routing TEXT,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );"""
        )
        conn.commit()

    def save_plan(
        self,
        plan_id,
        objective,
        decomposition,
        steps,
        alternatives,
        decision=None,
        uncertainty=None,
        routing=None,
        status="planned",
    ) -> None:
        conn = self._conn()
        now = utc_now_iso()
        conn.execute(
            """INSERT INTO plans
            (id, objective, decomposition, steps, alternatives, decision,
             uncertainty, routing, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                plan_id,
                objective,
                json.dumps(decomposition),
                json.dumps(steps),
                json.dumps(alternatives),
                json.dumps(decision) if decision else None,
                uncertainty,
                json.dumps(routing) if routing else None,
                status,
                now,
                now,
            ),
        )
        conn.commit()

    def get_plan(self, plan_id: str):
        conn = self._conn()
        row = conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        for f in ("decomposition", "steps", "alternatives", "decision", "routing"):
            if d.get(f):
                d[f] = json.loads(d[f])
        return d

    def list_plans(self, limit: int = 50, status: Optional[str] = None):
        conn = self._conn()
        if status:
            rows = conn.execute(
                "SELECT * FROM plans WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM plans ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            for f in ("decomposition", "steps", "alternatives", "decision", "routing"):
                if d.get(f):
                    d[f] = json.loads(d[f])
            out.append(d)
        return out

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn:
            conn.close()
            self._local.conn = None


class CognitiveArchitectService:
    def __init__(
        self,
        base_dir: str,
        config=None,
        storage=None,
        engine=None,
        logger=None,
        event_bus=None,
    ):
        self.config = config or load_cognitive_config(base_dir=base_dir)
        self.config.base_dir = base_dir
        self.config.validate()
        self.base_dir = base_dir
        self.storage = storage or CognitiveStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.engine = engine
        self.logger = logger
        self.event_bus = event_bus
        self._counter = 0

    def _log(self, level: str, msg: str, **ctx) -> None:
        if self.logger:
            self.logger.log(level, "cognitive_architect", msg, context=ctx)

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        if self.event_bus:
            try:
                self.event_bus.publish(topic, payload, source="cognitive_architect")
            except Exception:
                pass

    def close(self) -> None:
        if self._owns_storage and self.storage:
            self.storage.close()

    def status(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "phase": "02",
            "display_name": "Cognitive Architect",
            "config": self.config.to_public_dict(),
        }

    def decompose_task(self, objective: str, context: Optional[Dict] = None) -> Dict[str, Any]:
        context = context or {}
        subtasks: List[Dict[str, Any]] = []
        if " and " in objective or " then " in objective:
            parts = objective.replace(" then ", " and ").split(" and ")
            for i, part in enumerate(parts):
                subtasks.append({"id": "sub_" + str(i + 1), "description": part.strip(), "order": i + 1})
        else:
            subtasks.append({"id": "sub_1", "description": objective, "order": 1})
        subtasks = subtasks[: self.config.max_plan_steps]
        self._log("INFO", "task_decomposed", objective=objective, subtask_count=len(subtasks))
        return {"objective": objective, "subtasks": subtasks, "context": context}

    def compare_alternatives(self, objective: str, context: Optional[Dict] = None) -> List[Dict[str, Any]]:
        context = context or {}
        alternatives: List[Dict[str, Any]] = [
            {
                "id": "alt_1",
                "name": "Direct execution",
                "description": "Execute directly.",
                "pros": ["Simple", "Fast"],
                "cons": ["May miss edge cases"],
                "score": 0.7,
            },
            {
                "id": "alt_2",
                "name": "Decomposed execution",
                "description": "Break into subtasks.",
                "pros": ["Thorough", "Trackable"],
                "cons": ["Slower"],
                "score": 0.8,
            },
        ]
        return alternatives[: self.config.max_alternatives]

    def _compute_uncertainty(self, objective: str, steps: List, alternatives: List) -> float:
        base = 0.2
        if len(steps) > 5:
            base += 0.1
        if len(alternatives) < 2:
            base += 0.2
        if len(objective) < 10:
            base += 0.1
        return min(1.0, round(base, 2))

    def explain_decision(self, objective: str, steps: List, alternatives: List, uncertainty: float) -> Dict[str, Any]:
        best = max(alternatives, key=lambda a: a.get("score", 0)) if alternatives else None
        return {
            "chosen_alternative": best["id"] if best else None,
            "reasoning": "Selected best approach.",
            "uncertainty_flag": uncertainty >= self.config.uncertainty_threshold,
            "uncertainty_value": uncertainty,
            "step_count": len(steps),
        }

    def route(self, objective: str, context: Optional[Dict] = None) -> Dict[str, Any]:
        context = context or {}
        ol = objective.lower()
        routes: List[str] = []
        routing_map = {
            "research": ["web_hunter", "deep_reader", "knowledge_vault"],
            "code": ["code_intelligence"],
            "chat": ["ascension_chat", "multi_model_intelligence"],
            "simulation": ["simulation_engine", "oracle_engine"],
            "image": ["vision_intelligence"],
            "voice": ["voice_interface"],
            "security": ["dark_shield"],
            "memory": ["shadow_memory", "knowledge_vault"],
        }
        for kw, mods in routing_map.items():
            if kw in ol:
                routes.extend(mods)
        if not routes:
            routes = ["oracle_engine"]
        routes = list(dict.fromkeys(routes))
        return {"target_modules": routes, "objective": objective}

    def create_plan(self, objective: str, context: Optional[Dict] = None) -> Dict[str, Any]:
        context = context or {}
        decomp = self.decompose_task(objective, context)
        steps = [
            {
                "step_id": s["id"],
                "description": s["description"],
                "order": s["order"],
                "status": "pending",
                "uncertainty": 0.0,
            }
            for s in decomp["subtasks"]
        ]
        alternatives = self.compare_alternatives(objective, context)
        routing = self.route(objective, context)
        uncertainty = self._compute_uncertainty(objective, steps, alternatives)
        decision = self.explain_decision(objective, steps, alternatives, uncertainty)
        plan_id = "plan_" + uuid.uuid4().hex[:12]
        self.storage.save_plan(
            plan_id,
            objective,
            decomp["subtasks"],
            steps,
            alternatives,
            decision=decision,
            uncertainty=uncertainty,
            routing=routing,
            status="planned",
        )
        self._log("INFO", "plan_created", plan_id=plan_id)
        self._emit("cognitive.plan_created", {"plan_id": plan_id, "objective": objective})
        return {
            "plan_id": plan_id,
            "objective": objective,
            "decomposition": decomp["subtasks"],
            "steps": steps,
            "alternatives": alternatives,
            "decision": decision,
            "uncertainty": uncertainty,
            "routing": routing,
            "status": "planned",
        }

    def get_plan(self, plan_id: str):
        return self.storage.get_plan(plan_id)

    def list_plans(self, limit: int = 50, status: Optional[str] = None):
        return self.storage.list_plans(limit=limit, status=status)


from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth


class CognitiveArchitectModule(BaseModule):
    def __init__(self, config=None, service=None, dependencies=None):
        super().__init__(
            ModuleDescriptor(
                name="cognitive_architect",
                display_name="Cognitive Architect",
                category="cognitive",
                description="Task decomposition, multi-step planning, alternative comparison, decision explanations, uncertainty flags, routing.",
                phase="02",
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

    def start(self) -> None:
        if self._service is None:
            cfg = self._config or load_cognitive_config(self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = CognitiveArchitectService(
                base_dir=self.context.config.base_dir,
                config=cfg,
                engine=deps.get("engine"),
                logger=self.context.logger,
                event_bus=self.context.event_bus,
            )
            self._owns_service = True
        self._active = True

    def stop(self) -> None:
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
