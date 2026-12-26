"""
DARCK NEURAL CORE — Multi-Model Intelligence models & configuration (Phase 15)

Provider-agnostic model routing with text/vision adapters, free-only default
selection, paid-model gating, a model capability registry, and token/model usage
tracking. No external network calls are made by this module itself; adapters are
pluggable and testable without live credentials.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from threading import RLock
from typing import Any, Dict, List, Optional


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


# --- Enums ----------------------------------------------------------------

class ProviderType(str, Enum):
    OPENROUTER = "openrouter"
    DIRECT = "direct"
    OLLAMA = "ollama"


class ModelModality(str, Enum):
    TEXT = "text"
    VISION = "vision"


class PricingTier(str, Enum):
    FREE = "free"
    PAID = "paid"


class RoutingPolicy(str, Enum):
    FREE_ONLY = "free_only"
    PERMISSIVE = "permissive"


# --- Capability registry --------------------------------------------------

@dataclass
class ModelCapability:
    """Declared capability of a single model."""

    model_id: str
    provider: str
    modality: ModelModality
    pricing: PricingTier
    context_window: int
    supports_tools: bool = False
    supports_json_mode: bool = False
    max_output_tokens: int = 4096

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "provider": self.provider,
            "modality": self.modality.value,
            "pricing": self.pricing.value,
            "context_window": self.context_window,
            "supports_tools": self.supports_tools,
            "supports_json_mode": self.supports_json_mode,
            "max_output_tokens": self.max_output_tokens,
        }


@dataclass
class UsageRecord:
    """Per-model aggregated usage statistics."""

    model_id: str
    calls: int = 0
    total_tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    errors: int = 0
    last_used_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "calls": self.calls,
            "total_tokens": self.total_tokens,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "errors": self.errors,
            "last_used_at": self.last_used_at,
        }


class ModelCapabilityRegistry:
    """Registry of model capabilities. Thread-safe for registration and lookup."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._models: Dict[str, ModelCapability] = {}

    def register(self, capability: ModelCapability) -> None:
        with self._lock:
            self._models[capability.model_id] = capability

    def register_many(self, capabilities: List[ModelCapability]) -> None:
        with self._lock:
            for cap in capabilities:
                self._models[cap.model_id] = cap

    def get(self, model_id: str) -> Optional[ModelCapability]:
        with self._lock:
            return self._models.get(model_id)

    def list_all(self) -> List[ModelCapability]:
        with self._lock:
            return list(self._models.values())

    def list_by_modality(self, modality: ModelModality) -> List[ModelCapability]:
        with self._lock:
            return [c for c in self._models.values() if c.modality == modality]

    def free_models(self, modality: Optional[ModelModality] = None) -> List[ModelCapability]:
        with self._lock:
            return [
                c for c in self._models.values()
                if c.pricing == PricingTier.FREE and (modality is None or c.modality == modality)
            ]

    def paid_models(self, modality: Optional[ModelModality] = None) -> List[ModelCapability]:
        with self._lock:
            return [
                c for c in self._models.values()
                if c.pricing == PricingTier.PAID and (modality is None or c.modality == modality)
            ]

    def remove(self, model_id: str) -> bool:
        with self._lock:
            return self._models.pop(model_id, None) is not None

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            return {mid: cap.to_dict() for mid, cap in self._models.items()}


# --- Usage tracking -------------------------------------------------------

class UsageTracker:
    """Aggregates per-model token and call usage. Thread-safe."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._usage: Dict[str, UsageRecord] = {}

    def record(
        self,
        model_id: str,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        error: bool = False,
    ) -> None:
        total = int(prompt_tokens or 0) + int(completion_tokens or 0)
        with self._lock:
            rec = self._usage.get(model_id)
            if rec is None:
                rec = UsageRecord(model_id=model_id)
                self._usage[model_id] = rec
            rec.calls += 1
            rec.total_tokens += total
            rec.prompt_tokens += int(prompt_tokens or 0)
            rec.completion_tokens += int(completion_tokens or 0)
            if error:
                rec.errors += 1
            rec.last_used_at = utc_now_iso()

    def get(self, model_id: str) -> Optional[UsageRecord]:
        with self._lock:
            rec = self._usage.get(model_id)
            return rec.to_dict() if rec else None

    def list_all(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [rec.to_dict() for rec in self._usage.values()]

    def totals(self) -> Dict[str, Any]:
        with self._lock:
            calls = sum(r.calls for r in self._usage.values())
            total_tokens = sum(r.total_tokens for r in self._usage.values())
            prompt_tokens = sum(r.prompt_tokens for r in self._usage.values())
            completion_tokens = sum(r.completion_tokens for r in self._usage.values())
            errors = sum(r.errors for r in self._usage.values())
            return {
                "models": len(self._usage),
                "calls": calls,
                "total_tokens": total_tokens,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "errors": errors,
            }

    def reset(self) -> None:
        with self._lock:
            self._usage.clear()


# --- Config ---------------------------------------------------------------

@dataclass
class MultiModelConfig:
    """Runtime configuration for Phase 15 Multi-Model Intelligence."""

    config_file: str = "config/multi_model_intelligence.json"
    workspace_dir: str = "data/multi_model_workspace"

    # Routing policy: free_only (default) or permissive
    default_policy: str = RoutingPolicy.FREE_ONLY.value
    allow_paid_models: bool = False  # paid models strictly disabled unless explicitly permitted

    # Provider endpoints / credentials (opaque references, never hard-coded secrets)
    openrouter_api_key: Optional[str] = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    ollama_base_url: str = "http://127.0.0.1:11434"
    direct_default_provider: Optional[str] = None
    active_model: Optional[str] = None  # explicit active model override from env

    # Resource limits tuned for Windows 10/11 with 4 GB RAM
    max_request_tokens: int = 8192
    max_output_tokens: int = 2048
    request_timeout_s: float = 30.0
    max_retries: int = 2

    base_dir: str = field(default_factory=lambda: str(Path(__file__).resolve().parent.parent))

    def resolved_workspace_dir(self) -> Path:
        p = Path(self.workspace_dir)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        if self.default_policy not in (p.value for p in RoutingPolicy):
            raise ValueError(f"Invalid default_policy '{self.default_policy}'. Use free_only or permissive.")
        if self.max_request_tokens < 256 or self.max_request_tokens > 128 * 1024:
            raise ValueError("max_request_tokens must be between 256 and 131072.")
        if self.max_output_tokens < 64 or self.max_output_tokens > 32 * 1024:
            raise ValueError("max_output_tokens must be between 64 and 32768.")
        if self.request_timeout_s < 1.0 or self.request_timeout_s > 300.0:
            raise ValueError("request_timeout_s must be between 1.0 and 300.0 seconds.")
        if self.max_retries < 0 or self.max_retries > 10:
            raise ValueError("max_retries must be between 0 and 10.")

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        # Never expose raw OpenRouter API key in public summaries.
        data["openrouter_api_key_configured"] = bool(data.pop("openrouter_api_key", None))
        data["resolved_workspace_dir"] = str(self.resolved_workspace_dir())
        return data


def load_multi_model_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
) -> MultiModelConfig:
    """Load Multi-Model Intelligence config from JSON (if present) and validate it."""
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = MultiModelConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.is_file():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Multi-Model Intelligence config {target} must be a JSON object.")
        allowed = set(MultiModelConfig.__dataclass_fields__.keys())
        for key, value in payload.items():
            if key in allowed and key != "base_dir":
                setattr(cfg, key, value)
        cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_multi_model_config(cfg: MultiModelConfig, config_path: Optional[Path | str] = None) -> Path:
    """Validate and atomically write Multi-Model Intelligence configuration JSON."""
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp_path = target.with_suffix(target.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp_path, target)
    return target


__all__ = [
    "utc_now_iso",
    "ProviderType",
    "ModelModality",
    "PricingTier",
    "RoutingPolicy",
    "ModelCapability",
    "UsageRecord",
    "ModelCapabilityRegistry",
    "UsageTracker",
    "MultiModelConfig",
    "load_multi_model_config",
    "save_multi_model_config",
]
