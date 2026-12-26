"""
DARCK ASCENSION — Hungarian localization & reporting formatter (Phase 15)
Formats engine status, module summaries, log entries, and UI labels into Hungarian
for the Hungarian localization pack. No core module logic is modified.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.interfaces import ModuleState


# ---------------------------------------------------------------------------
# Hungarian label maps
# ---------------------------------------------------------------------------

_MODULE_STATE_HU: Dict[str, str] = {
    "registered": "Regisztrált",
    "starting": "Indítás",
    "operational": "Üzemeltetésben",
    "degraded": "Lehetséges",
    "inactive": "Inaktív",
    "stopping": "Leállítás",
    "failed": "Hiba",
    "unavailable": "Nem elérhető",
}


_ENGINE_STATE_HU: Dict[str, str] = {
    "stopped": "Leállítva",
    "initializing": "Inicializálás",
    "operational": "Üzemeltetésben",
    "degraded": "Lehetséges",
    "shutting_down": "Leállítás",
    "failed": "Hiba",
}


_MODULE_CATEGORY_HU: Dict[str, str] = {
    "core": "Mag",
    "intelligence": "Intelligencia",
    "security": "Biztonság",
    "memory": "Memória",
    "knowledge": "Tudás",
    "test": "Teszt",
}


_MODULE_LABEL_HU: Dict[str, str] = {
    "health_monitor": "Állapotfigyelő",
    "event_bus": "Eseménybusz",
    "scheduler": "Feladatütemező",
    "logging_system": "Naplózó rendszer",
    "oracle_engine": "Oracle motor",
    "dark_shield": "Dark Shield",
    "dark_evolution": "Dark Evolution",
    "simulation_engine": "Simulation Engine",
    "multi_model_intelligence": "Multi-Model Intelligencia",
    "cognitive_architect": "Kognitív építész",
    "dark_autonomy": "Dark Autonomy",
    "ghost_agent": "Ghost Agent",
    "dark_dev_studio": "Dark Dev Studio",
    "knowledge_vault": "Knowledge Vault",
    "shadow_memory": "Shadow Memory",
    "auto_learn": "Auto Learn",
    "dark_digital_twin": "Dark Digital Twin",
    "dark_personality_core": "Dark Personality Core",
    "dark_reality_engine": "Dark Reality Engine",
    "vision_intelligence": "Vision Intelligence",
    "voice_interface": "Voice Interface",
    "web_hunter": "Web Hunter",
    "deep_reader": "Deep Reader",
    "code_intelligence": "Code Intelligence",
    "ascension_chat": "Ascension Chat",
}


_ACTION_LABEL_HU: Dict[str, str] = {
    "start": "Indítás",
    "stop": "Leállítás",
    "restart": "Újraindítás",
    "enable": "Engedélyezés",
    "disable": "Tiltás",
}


_STATUS_TAG_HU: Dict[str, str] = {
    "ok": "Rendben",
    "warn": "Figyelmeztetés",
    "danger": "Veszély",
    "demo": "Demo",
    # Log levels
    "debug": "Hibakeresés",
    "info": "Rendben",
    "warning": "Figyelmeztetés",
    "error": "Veszély",
    "critical": "Kritikus",
}

_PROVIDER_HU: Dict[str, str] = {
    "openrouter": "OpenRouter",
    "direct": "Közvetlen",
    "ollama": "Ollama",
}

_POLICY_HU: Dict[str, str] = {
    "free_only": "Csak ingyenes",
    "permissive": "Engedélyezett",
}


class HuFormatter:
    """Hungarian formatter for engine status, module summaries, logs, and UI labels."""

    def __init__(self) -> None:
        pass

    # -- Module state ---------------------------------------------------------

    def module_state_hu(self, state: Optional[str]) -> str:
        """Return Hungarian label for a module state."""
        if state is None:
            return "Ismeretlen"
        return _MODULE_STATE_HU.get(state, state)

    # -- Engine state ---------------------------------------------------------

    def engine_state_hu(self, state: Optional[str]) -> str:
        """Return Hungarian label for an engine state."""
        if state is None:
            return "Ismeretlen"
        return _ENGINE_STATE_HU.get(state, state)

    # -- Module category ------------------------------------------------------

    def module_category_hu(self, category: Optional[str]) -> str:
        """Return Hungarian label for a module category."""
        if category is None:
            return "Ismeretlen"
        return _MODULE_CATEGORY_HU.get(category, category)

    # -- Module label ---------------------------------------------------------

    def module_label_hu(self, name: Optional[str]) -> str:
        """Return Hungarian display label for a module name."""
        if name is None:
            return "Ismeretlen"
        return _MODULE_LABEL_HU.get(name, name)

    # -- Action label ---------------------------------------------------------

    def action_label_hu(self, action: Optional[str]) -> str:
        """Return Hungarian label for a module lifecycle action."""
        if action is None:
            return "Művelet"
        return _ACTION_LABEL_HU.get(action, action)

    # -- Status tag -----------------------------------------------------------

    def status_tag_hu(self, tag: Optional[str]) -> str:
        """Return Hungarian label for a status tag."""
        if tag is None:
            return "Ismeretlen"
        return _STATUS_TAG_HU.get(tag, tag)

    # -- OpenRouter / model provider status ------------------------------------

    def provider_label_hu(self, provider: Optional[str]) -> str:
        """Return Hungarian label for a model provider."""
        if provider is None:
            return "Ismeretlen"
        return _PROVIDER_HU.get(provider, provider)

    def policy_label_hu(self, policy: Optional[str]) -> str:
        """Return Hungarian label for a routing policy."""
        if policy is None:
            return "Ismeretlen"
        return _POLICY_HU.get(policy, policy)

    def format_openrouter_status_hu(self, mm_status: Dict[str, Any]) -> Dict[str, Any]:
        """Format Multi-Model Intelligence status into Hungarian labels.

        Redacts API keys. Returns connection status, active model, and routing
        policy in Hungarian for MCC/UI display.
        """
        providers = mm_status.get("providers", {})
        openrouter = providers.get("openrouter", {}) if isinstance(providers.get("openrouter"), dict) else {}

        configured = bool(openrouter.get("configured", False) or mm_status.get("config", {}).get("openrouter_api_key_configured", False))
        base_url = openrouter.get("base_url", "")
        allow_paid = bool(mm_status.get("allow_paid_models", False))
        active_model = mm_status.get("active_model") or mm_status.get("config", {}).get("active_model")

        return {
            "configured": configured,
            "connected": configured,
            "provider_label": self.provider_label_hu("openrouter"),
            "provider_state_hu": "Konfigurálva" if configured else "Nem konfigurálva",
            "base_url": base_url,
            "active_model": active_model or "—",
            "active_model_label": active_model or "Nincs beállítva",
            "policy": mm_status.get("policy", "free_only"),
            "policy_hu": self.policy_label_hu(mm_status.get("policy", "free_only")),
            "allow_paid": allow_paid,
            "allow_paid_hu": "Engedélyezett" if allow_paid else "Csak ingyenes",
            "default_text_model": mm_status.get("default_text_model") or "—",
            "default_vision_model": mm_status.get("default_vision_model") or "—",
        }

    # -- Status report --------------------------------------------------------

    def format_status_report(self, status: Dict[str, Any]) -> Dict[str, Any]:
        """Format a full engine status dict into Hungarian labels.

        Returns a new dict with Hungarian keys/labels where applicable,
        preserving the original structure for programmatic use.
        """
        engine = status.get("engine", {})
        health = status.get("health", {})
        modules = status.get("modules", {})

        summary = modules.get("summary", {})
        items = modules.get("items", [])

        hu_items: List[Dict[str, Any]] = []
        for item in items:
            hu_items.append(
                {
                    "name": item.get("name", ""),
                    "label": self.module_label_hu(item.get("name")),
                    "display_name": item.get("display_name", ""),
                    "category": item.get("category", ""),
                    "category_hu": self.module_category_hu(item.get("category")),
                    "state": item.get("state", ""),
                    "state_hu": self.module_state_hu(item.get("state")),
                    "implemented": item.get("implemented", False),
                    "phase": item.get("phase", ""),
                    "error_count": item.get("error_count", 0),
                    "recovery_attempts": item.get("recovery_attempts", 0),
                    "disabled_reason": item.get("disabled_reason"),
                    "health": item.get("health"),
                    "details": item.get("details", {}),
                }
            )

        return {
            "engine": {
                "name": engine.get("name", "DARCK ASCENSION"),
                "state": engine.get("state", ""),
                "state_hu": self.engine_state_hu(engine.get("state")),
                "running": engine.get("running", False),
                "environment": engine.get("environment", ""),
            },
            "health": {
                "memory_used_percent": health.get("memory_used_percent"),
                "memory_available_mb": health.get("memory_available_mb"),
                "process_rss_mb": health.get("process_rss_mb"),
                "low_memory_warning": health.get("low_memory_warning", False),
                "uptime_s": health.get("uptime_s", 0),
                "thread_count": health.get("thread_count", 0),
            },
            "modules": {
                "summary": dict(summary),
                "summary_hu": {
                    "operational": summary.get("operational", 0),
                    "inactive": summary.get("inactive", 0),
                    "degraded": summary.get("degraded", 0),
                    "failed": summary.get("failed", 0),
                    "unavailable": summary.get("unavailable", 0),
                    "total": summary.get("total", 0),
                },
                "items": hu_items,
            },
            "scheduler": status.get("scheduler", {}),
            "event_bus": status.get("event_bus", {}),
            "logging": status.get("logging", {}),
        }

    # -- Log entry formatter ---------------------------------------------------

    def format_log_entry_hu(self, entry: Dict[str, Any]) -> str:
        """Format a single log entry into a Hungarian one-line string."""
        ts = entry.get("timestamp", "")[11:19] if entry.get("timestamp") else "--:--:--"
        level = entry.get("level", "INFO")
        source = entry.get("source", "")
        message = entry.get("message", "")
        error_msg = entry.get("error_message", "")
        level_hu = self.status_tag_hu(level.lower())
        parts = [f"{ts} [{level_hu}] {source}: {message}"]
        if error_msg:
            parts.append(f"  Hiba: {error_msg}")
        return " | ".join(parts)

    # -- Log summary -----------------------------------------------------------

    def format_log_summary_hu(self, stats: Dict[str, Any]) -> str:
        """Format logging statistics into a Hungarian summary string."""
        counts = stats.get("counts", {})
        return (
            f"Napló statisztika: "
            f"INFO={counts.get('INFO', 0)}, "
            f"WARNING={counts.get('WARNING', 0)}, "
            f"ERROR={counts.get('ERROR', 0)}, "
            f"CRITICAL={counts.get('CRITICAL', 0)}, "
            f"buffer={stats.get('buffered_entries', 0)}/{stats.get('buffer_capacity', 0)}"
        )

    # -- Module action banner --------------------------------------------------

    def format_module_action_banner_hu(
        self, module_name: str, action: str, ok: bool, state: Optional[str] = None
    ) -> str:
        """Format a module action result into a Hungarian banner line."""
        label = self.module_label_hu(module_name)
        action_hu = self.action_label_hu(action)
        state_hu = self.module_state_hu(state) if state else ""
        status_word = "sikeres" if ok else "sikertelen"
        state_part = f" ({state_hu})" if state_hu else ""
        return f"{label} → {action_hu}: {status_word}{state_part}"
