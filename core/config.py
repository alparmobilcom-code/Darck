"""
DARCK NEURAL CORE — Configuration Management (Phase 02)
Lightweight JSON + environment variable configuration with validation and atomic saves.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class CoreConfig:
    """Validated runtime configuration for NeuralCoreEngine."""

    app_name: str = "DARCK ASCENSION"
    environment: str = "local"
    host: str = "127.0.0.1"
    port: int = 5000

    # Lightweight resource limits tuned for Windows 10/11 & 4 GB RAM
    max_workers: int = 2
    max_task_history: int = 120
    event_history_size: int = 200
    log_buffer_size: int = 300
    log_max_bytes: int = 2 * 1024 * 1024  # 2 MB per rotating log file
    log_backup_count: int = 3
    log_level: str = "INFO"

    # Health monitoring & safe recovery
    health_check_interval_s: float = 15.0
    low_memory_threshold_mb: float = 512.0
    max_recovery_attempts: int = 2
    recovery_backoff_s: float = 0.25
    shutdown_timeout_s: float = 5.0

    # File paths (relative paths resolve against base_dir)
    base_dir: str = field(default_factory=lambda: str(Path(__file__).resolve().parent.parent))
    log_file: str = "logs/neural_core.jsonl"
    config_file: str = "config/engine.json"

    # Explicitly disabled implemented modules by name
    disabled_modules: List[str] = field(default_factory=list)

    # OpenRouter provider support (Phase 15 model layer).
    # All credential values come from DNC_* environment variables — never hard-coded.
    openrouter_api_key: Optional[str] = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    active_model: Optional[str] = None
    allow_paid_apis: bool = False  # Free-only policy unless explicitly permitted

    def resolved_log_path(self) -> Path:
        p = Path(self.log_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def validate(self) -> None:
        """Raise ValueError on invalid configuration fields."""
        valid_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if self.log_level.upper() not in valid_levels:
            raise ValueError(f"Invalid log_level '{self.log_level}'. Must be one of {sorted(valid_levels)}.")
        self.log_level = self.log_level.upper()

        if self.port < 1 or self.port > 65535:
            raise ValueError("port must be between 1 and 65535.")
        if self.max_workers < 1 or self.max_workers > 16:
            raise ValueError("max_workers must be between 1 and 16 (recommended: 2 for 4 GB RAM).")
        if self.max_task_history < 10:
            raise ValueError("max_task_history must be at least 10.")
        if self.event_history_size < 10:
            raise ValueError("event_history_size must be at least 10.")
        if self.log_buffer_size < 20:
            raise ValueError("log_buffer_size must be at least 20.")
        if self.health_check_interval_s < 0.05:
            raise ValueError("health_check_interval_s must be >= 0.05.")
        if self.low_memory_threshold_mb < 64.0:
            raise ValueError("low_memory_threshold_mb must be >= 64 MB.")
        if self.max_recovery_attempts < 0 or self.max_recovery_attempts > 10:
            raise ValueError("max_recovery_attempts must be between 0 and 10.")
        if self.recovery_backoff_s < 0.0:
            raise ValueError("recovery_backoff_s cannot be negative.")
        if self.shutdown_timeout_s <= 0.0:
            raise ValueError("shutdown_timeout_s must be positive.")

    def to_public_dict(self) -> Dict[str, Any]:
        """Return safe, JSON-serializable runtime configuration summary."""
        data = asdict(self)
        # Never expose raw OpenRouter API key in public summaries.
        if data.get("openrouter_api_key"):
            data["openrouter_api_key_configured"] = True
            data["openrouter_api_key"] = "<REDACTED>"
        data["resolved_log_path"] = str(self.resolved_log_path())
        data["resolved_config_path"] = str(self.resolved_config_path())
        return data


def _coerce_bool(raw: str) -> bool:
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def load_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
    apply_env: bool = True,
) -> CoreConfig:
    """
    Load configuration in precedence order:
    1. CoreConfig defaults
    2. JSON config file (if it exists)
    3. DNC_* environment variables (if apply_env=True)
    """
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = CoreConfig(base_dir=str(resolved_base))

    target_path = Path(config_path) if config_path else cfg.resolved_config_path()
    if target_path.exists():
        raw_text = target_path.read_text(encoding="utf-8")
        payload = json.loads(raw_text)
        if not isinstance(payload, dict):
            raise ValueError(f"Configuration file {target_path} must contain a JSON object.")
        allowed = set(CoreConfig.__dataclass_fields__.keys())
        for key, value in payload.items():
            if key in allowed and key != "base_dir":
                setattr(cfg, key, value)
        cfg.config_file = str(target_path)

    if apply_env:
        env_map = {
            "DNC_ENV": ("environment", str),
            "DNC_HOST": ("host", str),
            "DNC_PORT": ("port", int),
            "DNC_LOG_LEVEL": ("log_level", str),
            "DNC_MAX_WORKERS": ("max_workers", int),
            "DNC_HEALTH_INTERVAL": ("health_check_interval_s", float),
            "DNC_MAX_RECOVERY": ("max_recovery_attempts", int),
            "DNC_LOW_MEM_MB": ("low_memory_threshold_mb", float),
        }
        for env_key, (attr, caster) in env_map.items():
            val = os.environ.get(env_key)
            if val is not None and val.strip() != "":
                setattr(cfg, attr, caster(val.strip()))

        disabled_env = os.environ.get("DNC_DISABLED_MODULES")
        if disabled_env is not None:
            cfg.disabled_modules = [x.strip() for x in disabled_env.split(",") if x.strip()]

        # OpenRouter provider credentials (env-only, never from JSON).
        # Accept either DNC_OPENROUTER_API_KEY (prefixed, DARCK convention) or
        # OPENROUTER_API_KEY (bare convention) — either one marks the provider as configured.
        openrouter_key = os.environ.get("DNC_OPENROUTER_API_KEY") or os.environ.get("OPENROUTER_API_KEY")
        if openrouter_key is not None and openrouter_key.strip() != "":
            cfg.openrouter_api_key = openrouter_key.strip()
        openrouter_base = os.environ.get("DNC_OPENROUTER_BASE_URL")
        if openrouter_base is not None and openrouter_base.strip() != "":
            cfg.openrouter_base_url = openrouter_base.strip()
        active_model = os.environ.get("DNC_ACTIVE_MODEL")
        if active_model is not None and active_model.strip() != "":
            cfg.active_model = active_model.strip()
        allow_paid = os.environ.get("DNC_ALLOW_PAID_APIS")
        if allow_paid is not None and allow_paid.strip() != "":
            cfg.allow_paid_apis = _coerce_bool(allow_paid)

    cfg.validate()
    return cfg


def save_config(cfg: CoreConfig, config_path: Optional[Path | str] = None) -> Path:
    """Validate and atomically write configuration to JSON file."""
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp_path = target.with_suffix(target.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp_path, target)
    return target
