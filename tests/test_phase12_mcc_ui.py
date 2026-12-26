"""
DARCK ASCENSION — Phase 12 Focused Unit Tests
Tests branding unification, module enable/disable toggles, and MCC low-RAM CPU/RAM + active model readouts.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from core import (
    CoreConfig,
    NeuralCoreEngine,
    save_config,
    load_config,
)


class TestBranding(unittest.TestCase):
    """Verify DARCK ASCENSION branding is unified across user-facing surfaces."""

    def test_config_app_name(self):
        cfg = CoreConfig()
        self.assertEqual(cfg.app_name, "DARCK ASCENSION")

    def test_engine_json_app_name(self):
        cfg_path = Path("config/engine.json")
        payload = json.loads(cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["app_name"], "DARCK ASCENSION")

    def test_base_html_title_and_brand(self):
        html = Path("templates/base.html").read_text(encoding="utf-8")
        self.assertIn("DARCK ASCENSION", html)
        self.assertNotIn("DARCK NEURAL CORE", html)
        self.assertIn("Master Control Center", html)

    def test_app_docstring(self):
        source = Path("app.py").read_text(encoding="utf-8")
        self.assertIn("DARCK ASCENSION", source.split("\n")[1])

    def test_footer_brand(self):
        html = Path("templates/base.html").read_text(encoding="utf-8")
        self.assertIn("DARCK ASCENSION · Phase 01–12", html)


class TestModuleToggleAPI(unittest.TestCase):
    """Verify per-module enable/disable API endpoints work correctly."""

    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmpdir.name)
        self.cfg = CoreConfig(
            base_dir=str(self.tmp),
            log_file=str(self.tmp / "test_engine.jsonl"),
            health_check_interval_s=30.0,
            disabled_modules=[],
        )
        self.engine = NeuralCoreEngine(config=self.cfg)
        self.engine.start()

    def tearDown(self) -> None:
        self.engine.shutdown()
        self.tmpdir.cleanup()

    def test_disable_and_reenable_module(self):
        # Disable health_monitor
        resp = self.engine.stop_module("health_monitor")
        self.assertTrue(resp["ok"])
        self.assertEqual(self.engine.registry.get_module("health_monitor")["state"], "inactive")

        # Re-enable
        resp = self.engine.start_module("health_monitor")
        self.assertTrue(resp["ok"])
        self.assertEqual(self.engine.registry.get_module("health_monitor")["state"], "operational")

    def test_api_stop_then_start(self):
        flask_app = create_app(engine=self.engine, auto_start=False)
        client = flask_app.test_client()

        # Stop via API
        resp = client.post("/api/engine/modules/health_monitor/stop")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["ok"])

        # Start via API
        resp = client.post("/api/engine/modules/health_monitor/start")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["ok"])


class TestMCCReadoutsAPI(unittest.TestCase):
    """Verify Phase 12 MCC low-RAM CPU/RAM + active model readouts endpoint."""

    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmpdir.name)
        self.cfg = CoreConfig(
            base_dir=str(self.tmp),
            log_file=str(self.tmp / "test_engine.jsonl"),
            health_check_interval_s=30.0,
        )
        self.engine = NeuralCoreEngine(config=self.cfg)
        self.engine.start()

    def tearDown(self) -> None:
        self.engine.shutdown()
        self.tmpdir.cleanup()

    def test_mcc_readouts_endpoint(self):
        flask_app = create_app(engine=self.engine, auto_start=False)
        client = flask_app.test_client()

        resp = client.get("/api/engine/mcc-readouts")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["ok"])
        self.assertIn("ram", data)
        self.assertIn("models", data)

        ram = data["ram"]
        self.assertIn("total_mb", ram)
        self.assertIn("available_mb", ram)
        self.assertIn("used_percent", ram)
        self.assertIn("process_rss_mb", ram)
        self.assertIn("low_memory_warning", ram)

        models = data["models"]
        self.assertIn("default_text_model", models)
        self.assertIn("default_vision_model", models)
        self.assertIn("free_only_default", models)
        self.assertIn("allow_paid_models", models)
        self.assertIn("providers", models)
        self.assertIn("registry_count", models)


class TestEnableDisableConfigPersistence(unittest.TestCase):
    """Verify enable/disable toggles persist via config save/load."""

    def test_config_disabled_modules_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "engine.json"
            cfg = CoreConfig(base_dir=tmp, disabled_modules=["health_monitor", "web_hunter"])
            save_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())

            loaded = load_config(config_path=cfg_path, base_dir=tmp, apply_env=False)
            self.assertEqual(loaded.disabled_modules, ["health_monitor", "web_hunter"])

    def test_disabled_modules_env_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "engine.json"
            cfg = CoreConfig(base_dir=tmp, disabled_modules=[])
            save_config(cfg, cfg_path)

            with patch.dict(os.environ, {"DNC_DISABLED_MODULES": "web_hunter"}):
                loaded = load_config(config_path=cfg_path, base_dir=tmp, apply_env=True)
                self.assertEqual(loaded.disabled_modules, ["web_hunter"])


class TestSidebarLabelsNotTruncated(unittest.TestCase):
    """Verify sidebar labels are not truncated via CSS."""

    def test_nav_label_overflow_visible(self):
        css = Path("static/css/layout.css").read_text(encoding="utf-8")
        # Find the .nav-label declaration block and check it does not truncate text
        start = css.index(".nav-label {")
        # Find the matching closing brace by scanning forward
        depth = 0
        end = start
        for i, ch in enumerate(css[start:], start):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i
                    break
        nav_block = css[start:end + 1]
        self.assertIn("overflow: visible", nav_block)
        self.assertIn("white-space: normal", nav_block)
        self.assertNotIn("text-overflow: ellipsis", nav_block)


if __name__ == "__main__":
    unittest.main(verbosity=2)
