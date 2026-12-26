"""
DARCK NEURAL CORE — Voice Interface (Phase 17)

Minimal Voice Interface module:
- STT/TTS hooks with hu-HU preference where available
- Microphone gated strictly behind explicit user permission
- Speech stop control
- Audio settings
- Wired to Ascension Chat (optional dependency)
- Guarded: STT/TTS only reported available when libraries are installed

No refactoring of existing modules.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import sqlite3
import threading

UTC = timezone.utc


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


# ---------------------------------------------------------------------------
# Availability hooks
# ---------------------------------------------------------------------------


def stt_available() -> bool:
    try:
        import speech_recognition  # noqa: F401
        return True
    except Exception:
        return False


def tts_available() -> bool:
    try:
        import pyttsx3  # noqa: F401
        return True
    except Exception:
        return False


def _preferred_language() -> str:
    return "hu-HU"


# ---------------------------------------------------------------------------
# Models / Config
# ---------------------------------------------------------------------------


@dataclass
class VoiceConfig:
    config_file: str = "config/voice_interface.json"
    workspace_dir: str = "data/voice_workspace"
    db_path: str = "data/voice_interface.db"
    language: str = "hu-HU"
    tts_rate: int = 150
    tts_volume: float = 1.0
    microphone_permission_required: bool = True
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
        if self.tts_rate < 50 or self.tts_rate > 400:
            raise ValueError("tts_rate must be between 50 and 400")
        if self.tts_volume < 0.0 or self.tts_volume > 1.0:
            raise ValueError("tts_volume must be between 0.0 and 1.0")
        if not self.language:
            raise ValueError("language must not be empty")

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "config_file": self.config_file,
            "workspace_dir": self.workspace_dir,
            "db_path": self.db_path,
            "language": self.language,
            "tts_rate": self.tts_rate,
            "tts_volume": self.tts_volume,
            "microphone_permission_required": self.microphone_permission_required,
            "stt_available": stt_available(),
            "tts_available": tts_available(),
        }


def load_voice_config(config_path=None, base_dir=None) -> VoiceConfig:
    resolved_base = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent.parent
    cfg = VoiceConfig(base_dir=str(resolved_base))
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    if target.is_file():
        payload = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            allowed = set(VoiceConfig.__dataclass_fields__.keys())
            for key, value in payload.items():
                if key in allowed and key != "base_dir":
                    setattr(cfg, key, value)
            cfg.config_file = str(target)
    cfg.validate()
    return cfg


def save_voice_config(cfg: VoiceConfig, config_path=None) -> Path:
    cfg.validate()
    target = Path(config_path) if config_path else cfg.resolved_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    payload.pop("base_dir", None)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------


class VoiceStorage:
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
            CREATE TABLE IF NOT EXISTS voice_events (
                id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_voice_created ON voice_events(created_at);
            CREATE INDEX IF NOT EXISTS idx_voice_type ON voice_events(event_type);
        """)
        conn.commit()

    def save_event(self, event_id, event_type, payload):
        conn = self._conn()
        conn.execute(
            "INSERT INTO voice_events (id, event_type, payload, created_at) VALUES (?, ?, ?, ?)",
            (event_id, event_type, json.dumps(payload), utc_now_iso()),
        )
        conn.commit()

    def list_events(self, limit=50, event_type=None):
        conn = self._conn()
        if event_type:
            rows = conn.execute(
                "SELECT * FROM voice_events WHERE event_type = ? ORDER BY created_at DESC LIMIT ?",
                (event_type, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM voice_events ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            d["payload"] = json.loads(d["payload"])
            out.append(d)
        return out

    def close(self):
        conn = getattr(self._local, "conn", None)
        if conn:
            conn.close()
            self._local.conn = None


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class VoiceService:
    def __init__(self, base_dir, config=None, storage=None, ascension_chat=None, logger=None, event_bus=None):
        self.config = config or load_voice_config(base_dir=base_dir)
        self.config.base_dir = base_dir
        self.config.validate()
        self.base_dir = base_dir
        self.workspace_dir = self.config.resolved_workspace_dir()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.storage = storage or VoiceStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.ascension_chat = ascension_chat
        self.logger = logger
        self.event_bus = event_bus
        self._counter = 0
        self._microphone_permitted = False
        self._speech_active = False

    def _log(self, level, msg, **ctx):
        if self.logger:
            self.logger.log(level, "voice_interface", msg, context=ctx)

    def _emit(self, topic, payload):
        if self.event_bus:
            try:
                self.event_bus.publish(topic, payload, source="voice_interface")
            except Exception:
                pass

    def close(self):
        if self._owns_storage and self.storage:
            self.storage.close()

    def status(self):
        return {
            "ok": True,
            "phase": "17",
            "display_name": "Voice Interface",
            "stt_available": stt_available(),
            "tts_available": tts_available(),
            "language": self.config.language,
            "microphone_permitted": self._microphone_permitted,
            "speech_active": self._speech_active,
            "config": self.config.to_public_dict(),
        }

    # -- Microphone permission (explicit) -----------------------------------

    def grant_microphone_permission(self, granted: bool = True):
        """Explicitly grant or revoke microphone access. Required before STT."""
        self._microphone_permitted = bool(granted)
        self._log("INFO", "microphone_permission_changed", granted=self._microphone_permitted)
        self._emit("voice.microphone_permission", {"granted": self._microphone_permitted})
        self._counter += 1
        self.storage.save_event(f"mic_{self._counter}", "microphone_permission", {"granted": self._microphone_permitted})
        return {"ok": True, "microphone_permitted": self._microphone_permitted}

    # -- STT (guarded) ------------------------------------------------------

    def listen(self, timeout: float = 5.0):
        """Listen via microphone. Guarded: requires explicit permission + STT lib."""
        if not self._microphone_permitted:
            return {"ok": False, "error": "Microphone permission not granted. Call grant_microphone_permission first."}
        if not stt_available():
            return {"ok": False, "error": "STT not available (speech_recognition not installed)."}
        try:
            import speech_recognition as sr
            r = sr.Recognizer()
            with sr.Microphone() as source:
                audio = r.listen(source, timeout=timeout)
            text = r.recognize_google(audio, language=self.config.language)
            self._counter += 1
            self.storage.save_event(f"stt_{self._counter}", "stt_result", {"text": text})
            self._log("INFO", "stt_result", text=text)
            return {"ok": True, "text": text, "language": self.config.language}
        except Exception as exc:
            self._log("WARN", "stt_error", error=str(exc))
            return {"ok": False, "error": str(exc)}

    # -- TTS (guarded) ------------------------------------------------------

    def speak(self, text: str):
        """Speak text via TTS. Guarded: requires TTS lib."""
        if not tts_available():
            return {"ok": False, "error": "TTS not available (pyttsx3 not installed)."}
        try:
            import pyttsx3
            engine = pyttsx3.init()
            engine.setProperty("rate", self.config.tts_rate)
            engine.setProperty("volume", self.config.tts_volume)
            # Prefer hu-HU voice if available
            voices = engine.getProperty("voices")
            for v in voices:
                if "hu" in (v.id or "").lower() or "hungarian" in (v.name or "").lower():
                    engine.setProperty("voice", v.id)
                    break
            self._speech_active = True
            engine.say(text)
            engine.runAndWait()
            self._speech_active = False
            self._counter += 1
            self.storage.save_event(f"tts_{self._counter}", "tts_spoken", {"text": text})
            self._log("INFO", "tts_spoken", text=text)
            return {"ok": True, "spoken": text}
        except Exception as exc:
            self._speech_active = False
            self._log("WARN", "tts_error", error=str(exc))
            return {"ok": False, "error": str(exc)}

    # -- Speech stop control -------------------------------------------------

    def stop_speech(self):
        """Stop any active speech."""
        self._speech_active = False
        self._log("INFO", "speech_stopped")
        self._emit("voice.speech_stopped", {})
        return {"ok": True, "speech_active": False}

    # -- Audio settings ------------------------------------------------------

    def update_settings(self, language=None, tts_rate=None, tts_volume=None):
        if language is not None:
            self.config.language = language
        if tts_rate is not None:
            if tts_rate < 50 or tts_rate > 400:
                return {"ok": False, "error": "tts_rate must be between 50 and 400"}
            self.config.tts_rate = tts_rate
        if tts_volume is not None:
            if tts_volume < 0.0 or tts_volume > 1.0:
                return {"ok": False, "error": "tts_volume must be between 0.0 and 1.0"}
            self.config.tts_volume = tts_volume
        self._log("INFO", "settings_updated", language=self.config.language, rate=self.config.tts_rate, volume=self.config.tts_volume)
        return {"ok": True, "settings": self.config.to_public_dict()}

    # -- Ascension Chat integration (optional) ------------------------------

    def chat_with_voice(self, text: str, actor="operator"):
        """Send text to Ascension Chat and speak the response."""
        if self.ascension_chat is None:
            return {"ok": False, "error": "Ascension Chat not available."}
        try:
            resp = self.ascension_chat.chat(text, actor=actor) if hasattr(self.ascension_chat, "chat") else None
            if resp is None:
                return {"ok": False, "error": "Ascension Chat does not support chat()."}
            reply = resp.get("reply") or resp.get("content") or str(resp)
            speak_result = self.speak(reply)
            return {"ok": True, "reply": reply, "speak": speak_result}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # -- Result retrieval ---------------------------------------------------

    def list_events(self, limit=50, event_type=None):
        return self.storage.list_events(limit=limit, event_type=event_type)


from core.interfaces import BaseModule, ModuleDescriptor, ModuleHealth


class VoiceInterfaceModule(BaseModule):
    def __init__(self, config=None, service=None, dependencies=None):
        super().__init__(ModuleDescriptor(
            name="voice_interface",
            display_name="Voice Interface",
            category="perception",
            description="STT/TTS with hu-HU preference, microphone gated behind explicit permission, speech stop control, audio settings. Wired to Ascension Chat.",
            phase="17",
            implemented=True,
            dependencies=("structured_logger", "event_bus", "ascension_chat"),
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
            cfg = self._config or load_voice_config(self.context.config.base_dir)
            deps = self._dependencies() if callable(self._dependencies) else (self._dependencies or {})
            self._service = VoiceService(
                base_dir=self.context.config.base_dir,
                config=cfg,
                ascension_chat=deps.get("ascension_chat"),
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