"""
DARCK ASCENSION CHAT — Configuration & Data Contracts (Phase 11)

All provider credentials stay in environment variables; this module only records
the NAME of the environment variable that holds a key. No secret is ever persisted
in configuration files, SQLite, logs, or API responses.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


VALID_PROVIDER_KINDS = ("local", "openai_compatible", "anthropic", "gemini")

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
ALLOWED_TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".csv", ".json", ".py", ".js", ".mjs", ".cjs",
    ".ts", ".tsx", ".jsx", ".html", ".htm", ".css", ".xml", ".yaml", ".yml",
    ".log", ".ini", ".cfg", ".toml", ".sql", ".c", ".h", ".cpp", ".hpp",
    ".java", ".go", ".rs", ".rb", ".php", ".sh", ".bat", ".ps1", ".env.example",
}
ALLOWED_DOCUMENT_EXTENSIONS = {".pdf", ".docx"}
ALLOWED_UPLOAD_EXTENSIONS = ALLOWED_IMAGE_EXTENSIONS | ALLOWED_TEXT_EXTENSIONS | ALLOWED_DOCUMENT_EXTENSIONS
BLOCKED_UPLOAD_EXTENSIONS = {
    ".exe", ".dll", ".so", ".dylib", ".bat", ".cmd", ".com", ".scr", ".msi",
    ".ps1", ".vbs", ".jar", ".class", ".apk", ".bin", ".svg", ".html.svg",
}

# Extensions whose textual content can be decoded safely (we never execute them).
TEXT_LIKE_EXTENSIONS = ALLOWED_TEXT_EXTENSIONS - {".env.example"}


@dataclass
class ProviderConfig:
    """Provider-neutral connection definition. API keys are resolved from env vars at call time."""

    id: str
    label: str
    kind: str = "openai_compatible"
    enabled: bool = True
    requires_api_key: bool = True
    api_key_env: str = ""
    base_url: str = ""
    models: List[str] = field(default_factory=list)
    default_model: str = ""
    supports_vision: bool = False
    supports_streaming: bool = True
    note: str = ""
    extra_headers: Dict[str, str] = field(default_factory=dict)

    def validate(self) -> None:
        if not str(self.id or "").strip():
            raise ValueError("Provider id is required.")
        if self.kind not in VALID_PROVIDER_KINDS:
            raise ValueError(f"Invalid provider kind '{self.kind}' for provider '{self.id}'.")
        if not self.models:
            raise ValueError(f"Provider '{self.id}' must define at least one model.")
        if not self.default_model:
            self.default_model = self.models[0]
        if self.default_model not in self.models:
            raise ValueError(f"Provider '{self.id}' default_model '{self.default_model}' is not in its models list.")
        if self.kind in ("openai_compatible", "anthropic", "gemini") and not str(self.base_url or "").strip():
            raise ValueError(f"Provider '{self.id}' requires a base_url.")
        if self.requires_api_key and not str(self.api_key_env or "").strip():
            raise ValueError(f"Provider '{self.id}' requires an api_key_env environment variable name.")
        if self.api_key_env and not self.api_key_env.replace("_", "").isalnum():
            raise ValueError(f"Provider '{self.id}' api_key_env must be an environment variable name.")
        if self.kind == "local" and self.requires_api_key:
            raise ValueError("Local provider cannot require an API key.")

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["extra_headers"] = dict(self.extra_headers or {})
        return data


@dataclass
class ChatConfig:
    """Runtime configuration for Ascension Chat."""

    db_path: str = "data/ascension_chat.db"
    upload_dir: str = "data/ascension_chat_uploads"
    max_upload_bytes: int = 10 * 1024 * 1024
    max_attachments_per_message: int = 4
    max_extracted_chars: int = 16000
    max_history_messages: int = 24
    max_context_chars: int = 16000
    max_message_chars: int = 24000
    default_provider: str = "local"
    default_model: str = "darck-local-hu"
    default_language: str = "hu"
    temperature: float = 0.7
    max_tokens: int = 1800
    request_timeout_s: float = 90.0
    stream_chunk_chars: int = 18
    stream_delay_ms: int = 18
    allow_local_fallback: bool = True
    auto_title: bool = True
    base_dir: str = field(default_factory=lambda: str(Path(__file__).resolve().parent.parent))
    config_file: str = "config/ascension_chat.json"
    integrations: Dict[str, bool] = field(default_factory=lambda: {
        "knowledge_vault": True,
        "shadow_memory": True,
        "oracle": True,
        "ghost_agent": True,
        "simulation": True,
        "vision": True,
        "voice_ui": True,
    })
    providers: List[ProviderConfig] = field(default_factory=list)

    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_upload_dir(self) -> Path:
        p = Path(self.upload_dir)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def resolved_config_path(self) -> Path:
        p = Path(self.config_file)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def provider_map(self) -> Dict[str, ProviderConfig]:
        return {p.id: p for p in self.providers}

    def get_provider(self, provider_id: str) -> Optional[ProviderConfig]:
        for p in self.providers:
            if p.id == provider_id:
                return p
        return None

    def validate(self) -> None:
        if self.max_upload_bytes < 1024 or self.max_upload_bytes > 50 * 1024 * 1024:
            raise ValueError("max_upload_bytes must be between 1 KB and 50 MB.")
        if self.max_attachments_per_message < 1 or self.max_attachments_per_message > 8:
            raise ValueError("max_attachments_per_message must be between 1 and 8.")
        if self.max_extracted_chars < 200 or self.max_extracted_chars > 200000:
            raise ValueError("max_extracted_chars must be between 200 and 200000.")
        if self.max_history_messages < 2 or self.max_history_messages > 100:
            raise ValueError("max_history_messages must be between 2 and 100.")
        if self.max_context_chars < 500 or self.max_context_chars > 100000:
            raise ValueError("max_context_chars must be between 500 and 100000.")
        if self.max_message_chars < 500 or self.max_message_chars > 200000:
            raise ValueError("max_message_chars must be between 500 and 200000.")
        if not (0.0 <= float(self.temperature) <= 2.0):
            raise ValueError("temperature must be between 0.0 and 2.0.")
        if int(self.max_tokens) < 64 or int(self.max_tokens) > 32000:
            raise ValueError("max_tokens must be between 64 and 32000.")
        if float(self.request_timeout_s) < 2.0 or float(self.request_timeout_s) > 600.0:
            raise ValueError("request_timeout_s must be between 2 and 600 seconds.")
        if int(self.stream_chunk_chars) < 1 or int(self.stream_chunk_chars) > 400:
            raise ValueError("stream_chunk_chars must be between 1 and 400.")
        if int(self.stream_delay_ms) < 0 or int(self.stream_delay_ms) > 2000:
            raise ValueError("stream_delay_ms must be between 0 and 2000.")
        if not self.providers:
            raise ValueError("At least one provider must be configured.")
        seen = set()
        for prov in self.providers:
            prov.validate()
            if prov.id in seen:
                raise ValueError(f"Duplicate provider id '{prov.id}'.")
            seen.add(prov.id)
        default = self.get_provider(self.default_provider)
        if default is None:
            raise ValueError(f"default_provider '{self.default_provider}' is not defined.")
        if not default.enabled:
            raise ValueError("default_provider must be enabled.")
        if self.default_provider == "local" and self.default_model not in default.models:
            self.default_model = default.default_model
        if not self.default_model:
            self.default_model = default.default_model
        if self.default_model not in default.models:
            # Keep the default model aligned with the provider definition.
            self.default_model = default.default_model

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["resolved_db_path"] = str(self.resolved_db_path())
        data["resolved_upload_dir"] = str(self.resolved_upload_dir())
        data["resolved_config_path"] = str(self.resolved_config_path())
        data.pop("providers", None) if False else None
        data["providers"] = [p.to_public_dict() for p in self.providers]
        return data


def default_providers() -> List[ProviderConfig]:
    """Built-in provider presets. Secrets are never stored here, only env var names."""
    return [
        ProviderConfig(
            id="local",
            label="DARCK Local Synth (offline)",
            kind="local",
            enabled=True,
            requires_api_key=False,
            api_key_env="",
            base_url="",
            models=["darck-local-hu"],
            default_model="darck-local-hu",
            supports_vision=False,
            supports_streaming=True,
            note="Determinisztikus, offline magyar asszisztens. Nem neurális LLM: külső API-kulcs nélkül is működik, a Vault/Memory kontextusból és egyszerű szabályokból dolgozik.",
        ),
        ProviderConfig(
            id="openai",
            label="OpenAI",
            kind="openai_compatible",
            enabled=True,
            requires_api_key=True,
            api_key_env="OPENAI_API_KEY",
            base_url="https://api.openai.com/v1",
            models=["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1"],
            default_model="gpt-4o-mini",
            supports_vision=True,
            supports_streaming=True,
            note="OpenAI Chat Completions API (streaming SSE).",
        ),
        ProviderConfig(
            id="openrouter",
            label="OpenRouter",
            kind="openai_compatible",
            enabled=True,
            requires_api_key=True,
            api_key_env="OPENROUTER_API_KEY",
            base_url="https://openrouter.ai/api/v1",
            models=["openai/gpt-4o-mini", "anthropic/claude-3.5-sonnet", "google/gemini-2.0-flash-001"],
            default_model="openai/gpt-4o-mini",
            supports_vision=True,
            supports_streaming=True,
            note="OpenRouter OpenAI-kompatibilis végpont.",
            extra_headers={"X-Title": "DARCK ASCENSION CHAT"},
        ),
        ProviderConfig(
            id="ollama",
            label="Ollama (local)",
            kind="openai_compatible",
            enabled=True,
            requires_api_key=False,
            api_key_env="",
            base_url="http://127.0.0.1:11434/v1",
            models=["llama3.1:8b", "qwen2.5:7b", "mistral:7b"],
            default_model="llama3.1:8b",
            supports_vision=False,
            supports_streaming=True,
            note="Helyi Ollama szerver OpenAI-kompatibilis végpontja (API-kulcs nem szükséges).",
        ),
        ProviderConfig(
            id="anthropic",
            label="Anthropic Claude",
            kind="anthropic",
            enabled=True,
            requires_api_key=True,
            api_key_env="ANTHROPIC_API_KEY",
            base_url="https://api.anthropic.com/v1",
            models=["claude-3-5-haiku-latest", "claude-3-5-sonnet-latest", "claude-sonnet-4-20250514"],
            default_model="claude-3-5-haiku-latest",
            supports_vision=True,
            supports_streaming=True,
            note="Anthropic Messages API (streaming SSE).",
        ),
        ProviderConfig(
            id="gemini",
            label="Google Gemini",
            kind="gemini",
            enabled=True,
            requires_api_key=True,
            api_key_env="GEMINI_API_KEY",
            base_url="https://generativelanguage.googleapis.com/v1beta",
            models=["gemini-2.0-flash", "gemini-2.5-flash", "gemini-1.5-flash"],
            default_model="gemini-2.0-flash",
            supports_vision=True,
            supports_streaming=True,
            note="Google Generative Language API (streaming SSE).",
        ),
    ]


def load_chat_config(
    config_path: Optional[Path | str] = None,
    base_dir: Optional[Path | str] = None,
) -> ChatConfig:
    """Load chat configuration: defaults -> JSON file -> environment overrides."""
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = ChatConfig(base_dir=str(resolved_base), providers=default_providers())
    target = Path(config_path) if config_path else cfg.resolved_config_path()

    if target.exists():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Chat configuration {target} must contain a JSON object.")
        allowed = set(ChatConfig.__dataclass_fields__.keys())
        for key, value in payload.items():
            if key not in allowed or key in ("base_dir", "config_file"):
                continue
            if key == "providers":
                if not isinstance(value, list):
                    raise ValueError("providers must be a list.")
                cfg.providers = [ProviderConfig(**item) for item in value if isinstance(item, dict)]
            elif key == "integrations":
                if isinstance(value, dict):
                    merged = dict(cfg.integrations)
                    merged.update({str(k): bool(v) for k, v in value.items()})
                    cfg.integrations = merged
            else:
                setattr(cfg, key, value)
        cfg.config_file = str(target)

    # Non-secret, optional environment overrides (API keys are NEVER copied into config).
    env_provider = os.environ.get("DNC_CHAT_PROVIDER", "").strip()
    if env_provider and cfg.get_provider(env_provider) is not None:
        cfg.default_provider = env_provider
        prov = cfg.get_provider(env_provider)
        if prov is not None:
            cfg.default_model = prov.default_model
    env_model = os.environ.get("DNC_CHAT_MODEL", "").strip()
    if env_model:
        cfg.default_model = env_model
    env_delay = os.environ.get("DNC_CHAT_STREAM_DELAY_MS", "").strip()
    if env_delay.isdigit():
        cfg.stream_delay_ms = int(env_delay)

    # Optional per-provider base URL override, e.g. DNC_CHAT_BASE_URL_OPENAI=http://127.0.0.1:9000/v1
    for prov in cfg.providers:
        override = os.environ.get(f"DNC_CHAT_BASE_URL_{prov.id.upper()}", "").strip()
        if override:
            prov.base_url = override
        env_name_override = os.environ.get(f"DNC_CHAT_API_KEY_ENV_{prov.id.upper()}", "").strip()
        if env_name_override:
            prov.api_key_env = env_name_override
            prov.requires_api_key = True
        model_override = os.environ.get(f"DNC_CHAT_MODEL_{prov.id.upper()}", "").strip()
        if model_override and model_override not in prov.models:
            prov.models.append(model_override)
        if prov.id == cfg.default_provider and env_model:
            if env_model not in prov.models:
                prov.models.append(env_model)

    cfg.validate()
    return cfg


def save_chat_config(cfg: ChatConfig, config_path: Optional[Path | str] = None) -> Path:
    """Validate and atomically persist chat configuration (no secrets are present)."""
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    payload.pop("config_file", None)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, target)
    return target
