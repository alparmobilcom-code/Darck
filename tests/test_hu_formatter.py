"""
DARCK ASCENSION — Hungarian Formatter Focused Unit Tests
Tests HuFormatter label maps, status report formatting, log entry/summary formatting,
module action banners, OpenRouter config loading/redaction, and Hungarian OpenRouter
status formatting. No core module logic is modified.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.config import CoreConfig, load_config
from core.hu_formatter import HuFormatter


class TestOpenRouterConfig(unittest.TestCase):
    """Verify OpenRouter config fields load from env and are redacted in public dict."""

    def test_defaults_are_free_only_without_key(self) -> None:
        cfg = CoreConfig()
        self.assertIsNone(cfg.openrouter_api_key)
        self.assertEqual(cfg.openrouter_base_url, "https://openrouter.ai/api/v1")
        self.assertIsNone(cfg.active_model)
        self.assertFalse(cfg.allow_paid_apis)

    def test_env_loading(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "engine.json"
            with patch.dict(os.environ, {
                "DNC_OPENROUTER_API_KEY": "sk-or-test-key-12345",
                "DNC_ACTIVE_MODEL": "anthropic/claude-3-haiku",
                "DNC_ALLOW_PAID_APIS": "true",
            }):
                cfg = load_config(config_path=cfg_path, base_dir=tmp, apply_env=True)
                self.assertEqual(cfg.openrouter_api_key, "sk-or-test-key-12345")
                self.assertEqual(cfg.active_model, "anthropic/claude-3-haiku")
                self.assertTrue(cfg.allow_paid_apis)

    def test_free_only_when_allow_paid_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "engine.json"
            with patch.dict(os.environ, {"DNC_ALLOW_PAID_APIS": "false"}, clear=True):
                cfg = load_config(config_path=cfg_path, base_dir=tmp, apply_env=True)
                self.assertFalse(cfg.allow_paid_apis)

    def test_api_key_redacted_in_public_dict(self) -> None:
        cfg = CoreConfig(openrouter_api_key="sk-or-test-secret")
        public = cfg.to_public_dict()
        self.assertTrue(public["openrouter_api_key_configured"])
        self.assertEqual(public["openrouter_api_key"], "<REDACTED>")
        # The real secret must not appear anywhere.
        self.assertNotIn("sk-or-test-secret", json.dumps(public))


class TestHuFormatterLabels(unittest.TestCase):
    """Verify Hungarian label maps return correct translations."""

    def setUp(self) -> None:
        self.fmt = HuFormatter()

    def test_module_state_labels(self) -> None:
        self.assertEqual(self.fmt.module_state_hu("operational"), "Üzemeltetésben")
        self.assertEqual(self.fmt.module_state_hu("degraded"), "Lehetséges")
        self.assertEqual(self.fmt.module_state_hu("failed"), "Hiba")
        self.assertEqual(self.fmt.module_state_hu("unavailable"), "Nem elérhető")
        self.assertEqual(self.fmt.module_state_hu("inactive"), "Inaktív")
        self.assertEqual(self.fmt.module_state_hu(None), "Ismeretlen")
        self.assertEqual(self.fmt.module_state_hu("unknown_state"), "unknown_state")

    def test_engine_state_labels(self) -> None:
        self.assertEqual(self.fmt.engine_state_hu("operational"), "Üzemeltetésben")
        self.assertEqual(self.fmt.engine_state_hu("initializing"), "Inicializálás")
        self.assertEqual(self.fmt.engine_state_hu("shutting_down"), "Leállítás")
        self.assertEqual(self.fmt.engine_state_hu(None), "Ismeretlen")

    def test_module_category_labels(self) -> None:
        self.assertEqual(self.fmt.module_category_hu("core"), "Mag")
        self.assertEqual(self.fmt.module_category_hu("security"), "Biztonság")
        self.assertEqual(self.fmt.module_category_hu("intelligence"), "Intelligencia")
        self.assertEqual(self.fmt.module_category_hu(None), "Ismeretlen")

    def test_module_labels(self) -> None:
        self.assertEqual(self.fmt.module_label_hu("health_monitor"), "Állapotfigyelő")
        self.assertEqual(self.fmt.module_label_hu("oracle_engine"), "Oracle motor")
        self.assertEqual(self.fmt.module_label_hu("dark_shield"), "Dark Shield")
        self.assertEqual(self.fmt.module_label_hu(None), "Ismeretlen")
        self.assertEqual(self.fmt.module_label_hu("nonexistent_module"), "nonexistent_module")

    def test_action_labels(self) -> None:
        self.assertEqual(self.fmt.action_label_hu("start"), "Indítás")
        self.assertEqual(self.fmt.action_label_hu("stop"), "Leállítás")
        self.assertEqual(self.fmt.action_label_hu("restart"), "Újraindítás")
        self.assertEqual(self.fmt.action_label_hu("enable"), "Engedélyezés")
        self.assertEqual(self.fmt.action_label_hu("disable"), "Tiltás")
        self.assertEqual(self.fmt.action_label_hu(None), "Művelet")

    def test_status_tags(self) -> None:
        self.assertEqual(self.fmt.status_tag_hu("ok"), "Rendben")
        self.assertEqual(self.fmt.status_tag_hu("warn"), "Figyelmeztetés")
        self.assertEqual(self.fmt.status_tag_hu("danger"), "Veszély")
        self.assertEqual(self.fmt.status_tag_hu(None), "Ismeretlen")


class TestHuFormatterStatusReport(unittest.TestCase):
    """Verify status report formatting preserves structure with Hungarian labels."""

    def setUp(self) -> None:
        self.fmt = HuFormatter()
        self.status = {
            "engine": {
                "name": "DARCK ASCENSION",
                "state": "operational",
                "running": True,
                "environment": "local",
            },
            "health": {
                "memory_used_percent": 42.5,
                "memory_available_mb": 1024.0,
                "process_rss_mb": 64.0,
                "low_memory_warning": False,
                "uptime_s": 1234.5,
                "thread_count": 12,
            },
            "modules": {
                "summary": {
                    "operational": 5,
                    "inactive": 1,
                    "degraded": 0,
                    "failed": 0,
                    "unavailable": 0,
                    "total": 6,
                },
                "items": [
                    {
                        "name": "health_monitor",
                        "display_name": "Health Monitor",
                        "category": "core",
                        "phase": "02",
                        "implemented": True,
                        "state": "operational",
                        "error_count": 0,
                        "recovery_attempts": 0,
                        "disabled_reason": None,
                        "health": {"healthy": True, "message": "ok"},
                        "details": {},
                    },
                    {
                        "name": "oracle_engine",
                        "display_name": "Oracle Engine",
                        "category": "intelligence",
                        "phase": "12",
                        "implemented": True,
                        "state": "degraded",
                        "error_count": 1,
                        "recovery_attempts": 1,
                        "disabled_reason": None,
                        "health": {"healthy": False, "message": "unhealthy"},
                        "details": {},
                    },
                ],
            },
            "scheduler": {"running": True, "active_count": 2},
            "event_bus": {"events": 10},
            "logging": {"level": "INFO"},
        }

    def test_format_status_report_keys(self) -> None:
        result = self.fmt.format_status_report(self.status)
        self.assertIn("engine", result)
        self.assertIn("health", result)
        self.assertIn("modules", result)
        self.assertIn("scheduler", result)
        self.assertIn("event_bus", result)
        self.assertIn("logging", result)

    def test_format_status_report_engine(self) -> None:
        result = self.fmt.format_status_report(self.status)
        eng = result["engine"]
        self.assertEqual(eng["state"], "operational")
        self.assertEqual(eng["state_hu"], "Üzemeltetésben")
        self.assertTrue(eng["running"])
        self.assertEqual(eng["environment"], "local")

    def test_format_status_report_modules(self) -> None:
        result = self.fmt.format_status_report(self.status)
        mods = result["modules"]
        self.assertEqual(mods["summary"]["operational"], 5)
        self.assertEqual(mods["summary_hu"]["operational"], 5)
        self.assertEqual(len(mods["items"]), 2)
        hm = mods["items"][0]
        self.assertEqual(hm["name"], "health_monitor")
        self.assertEqual(hm["label"], "Állapotfigyelő")
        self.assertEqual(hm["state_hu"], "Üzemeltetésben")
        oe = mods["items"][1]
        self.assertEqual(oe["state_hu"], "Lehetséges")


class TestHuFormatterLogs(unittest.TestCase):
    """Verify log entry and summary formatting."""

    def setUp(self) -> None:
        self.fmt = HuFormatter()

    def test_format_log_entry_basic(self) -> None:
        entry = {
            "timestamp": "2026-01-01T12:34:56+00:00",
            "level": "INFO",
            "source": "core.engine",
            "message": "Engine started",
        }
        result = self.fmt.format_log_entry_hu(entry)
        self.assertIn("12:34:56", result)
        self.assertIn("Rendben", result)
        self.assertIn("core.engine", result)
        self.assertIn("Engine started", result)

    def test_format_log_entry_with_error(self) -> None:
        entry = {
            "timestamp": "2026-01-01T12:34:56+00:00",
            "level": "ERROR",
            "source": "core.module",
            "message": "Start failed",
            "error_message": "Connection refused",
        }
        result = self.fmt.format_log_entry_hu(entry)
        self.assertIn("Veszély", result)
        self.assertIn("Hiba: Connection refused", result)

    def test_format_log_summary(self) -> None:
        stats = {
            "level": "INFO",
            "buffered_entries": 50,
            "buffer_capacity": 300,
            "counts": {"INFO": 40, "WARNING": 5, "ERROR": 4, "CRITICAL": 1},
        }
        result = self.fmt.format_log_summary_hu(stats)
        self.assertIn("Napló statisztika", result)
        self.assertIn("INFO=40", result)
        self.assertIn("WARNING=5", result)
        self.assertIn("ERROR=4", result)
        self.assertIn("CRITICAL=1", result)
        self.assertIn("50/300", result)


class TestHuFormatterModuleActionBanner(unittest.TestCase):
    """Verify module action banner formatting."""

    def setUp(self) -> None:
        self.fmt = HuFormatter()

    def test_format_module_action_banner_success(self) -> None:
        result = self.fmt.format_module_action_banner_hu(
            "health_monitor", "start", True, state="operational"
        )
        self.assertIn("Állapotfigyelő", result)
        self.assertIn("Indítás", result)
        self.assertIn("sikeres", result)
        self.assertIn("Üzemeltetésben", result)

    def test_format_module_action_banner_failure(self) -> None:
        result = self.fmt.format_module_action_banner_hu(
            "oracle_engine", "start", False, state="failed"
        )
        self.assertIn("Oracle motor", result)
        self.assertIn("Indítás", result)
        self.assertIn("sikertelen", result)
        self.assertIn("Hiba", result)


class TestHuFormatterOpenRouter(unittest.TestCase):
    """Verify Hungarian OpenRouter status formatter."""

    def setUp(self) -> None:
        self.fmt = HuFormatter()

    def test_format_openrouter_status_configured(self) -> None:
        mm_status = {
            "policy": "free_only",
            "allow_paid_models": False,
            "active_model": "anthropic/claude-3-haiku",
            "default_text_model": "anthropic/claude-3-haiku",
            "default_vision_model": None,
            "providers": {
                "openrouter": {"configured": True, "base_url": "https://openrouter.ai/api/v1"},
                "direct": False,
                "ollama": False,
            },
            "config": {"openrouter_api_key_configured": True},
        }
        result = self.fmt.format_openrouter_status_hu(mm_status)
        self.assertTrue(result["configured"])
        self.assertEqual(result["provider_label"], "OpenRouter")
        self.assertEqual(result["provider_state_hu"], "Konfigurálva")
        self.assertEqual(result["active_model"], "anthropic/claude-3-haiku")
        self.assertEqual(result["active_model_label"], "anthropic/claude-3-haiku")
        self.assertEqual(result["policy_hu"], "Csak ingyenes")
        self.assertEqual(result["allow_paid_hu"], "Csak ingyenes")
        self.assertFalse(result["allow_paid"])

    def test_format_openrouter_status_not_configured(self) -> None:
        mm_status = {
            "policy": "free_only",
            "allow_paid_models": False,
            "active_model": None,
            "default_text_model": None,
            "default_vision_model": None,
            "providers": {
                "openrouter": {"configured": False, "base_url": ""},
                "direct": False,
                "ollama": False,
            },
            "config": {"openrouter_api_key_configured": False},
        }
        result = self.fmt.format_openrouter_status_hu(mm_status)
        self.assertFalse(result["configured"])
        self.assertEqual(result["provider_state_hu"], "Nem konfigurálva")
        self.assertEqual(result["active_model"], "—")
        self.assertEqual(result["active_model_label"], "Nincs beállítva")

    def test_provider_and_policy_labels(self) -> None:
        self.assertEqual(self.fmt.provider_label_hu("openrouter"), "OpenRouter")
        self.assertEqual(self.fmt.provider_label_hu("direct"), "Közvetlen")
        self.assertEqual(self.fmt.provider_label_hu("ollama"), "Ollama")
        self.assertEqual(self.fmt.provider_label_hu(None), "Ismeretlen")
        self.assertEqual(self.fmt.policy_label_hu("free_only"), "Csak ingyenes")
        self.assertEqual(self.fmt.policy_label_hu("permissive"), "Engedélyezett")
        self.assertEqual(self.fmt.policy_label_hu(None), "Ismeretlen")


if __name__ == "__main__":
    unittest.main(verbosity=2)
