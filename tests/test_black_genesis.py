"""
DARK CODEX: BLACK GENESIS — Focused Unit Tests
Verifies the read-only status endpoint, theme assets, and that the main
overview template contains the digital eye and BLACK CORE panel.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app import create_app
from core import CoreConfig, NeuralCoreEngine


class TestBlackGenesisStatusAPI(unittest.TestCase):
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
        self.flask_app = create_app(engine=self.engine, auto_start=False)
        self.client = self.flask_app.test_client()

    def tearDown(self) -> None:
        self.engine.shutdown()
        self.tmpdir.cleanup()

    def test_codex_status_shape(self) -> None:
        resp = self.client.get("/api/codex/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["ok"])
        self.assertIn("engine", data)
        self.assertIn("health", data)
        self.assertIn("modules", data)
        self.assertEqual(len(data["modules"]), 9)
        ids = {m["id"] for m in data["modules"]}
        self.assertEqual(ids, {
            "black_core", "shadow_archive", "codex_engine", "obsidian_shield",
            "deep_void", "phantom_matrix", "neural_evolution", "forbidden_vault", "black_box",
        })
        for mod in data["modules"]:
            self.assertIn(mod["state"], {"OPERATIONAL", "PROCESSING", "INACTIVE", "ERROR", "UNKNOWN"})
            self.assertTrue(mod["internal_name"])
            self.assertTrue(mod["endpoint"])
        self.assertIn("cpu_percent", data["health"])
        self.assertIn("last_success", data)
        self.assertIn("last_error", data)

    def test_codex_status_black_core_operational(self) -> None:
        data = self.client.get("/api/codex/status").get_json()
        core = next(m for m in data["modules"] if m["id"] == "black_core")
        self.assertIn(core["state"], {"OPERATIONAL", "PROCESSING"})
        self.assertEqual(data["engine"]["state"], "operational")

    def test_overview_renders_black_genesis_markup(self) -> None:
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn('id="bgEyeCanvas"', html)
        self.assertIn('id="bgCorePanel"', html)
        self.assertIn('id="bgModuleGrid"', html)
        self.assertIn('id="bgTerminalOutput"', html)
        self.assertIn('id="bgCoreUpdated"', html)
        self.assertIn("BLACK GENESIS", html)
        self.assertIn("THE VOID IS AWAKE.", html)

    def test_system_status_endpoint(self) -> None:
        resp = self.client.get("/api/system-status")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.is_json)
        data = resp.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["state"], "online")
        self.assertTrue(data["backend"]["connected"])
        for key in ("ai_core", "modules", "module_states", "processing", "errors", "performance"):
            self.assertIn(key, data)
        self.assertEqual(data["ai_core"]["raw_state"], "operational")
        self.assertIn(data["ai_core"]["state"], {"OPERATIONAL", "PROCESSING"})
        # Module states come from the real registry, not random values.
        valid = {"OPERATIONAL", "PROCESSING", "INACTIVE", "ERROR", "UNKNOWN"}
        self.assertEqual(len(data["module_states"]), 9)
        for state in data["module_states"].values():
            self.assertIn(state, valid)
        self.assertIn("black_core", data["module_states"])
        perf = data["performance"]
        for key in ("cpu_percent", "memory_used_percent", "uptime_s", "active_module_count", "processing_time_ms"):
            self.assertIn(key, perf)
        self.assertIsInstance(perf["active_module_count"], int)
        self.assertGreaterEqual(perf["active_module_count"], 1)
        self.assertGreaterEqual(perf["uptime_s"], 0)
        if perf["cpu_percent"] is not None:
            self.assertGreaterEqual(perf["cpu_percent"], 0.0)
            self.assertLessEqual(perf["cpu_percent"], 100.0)
        self.assertIsInstance(data["errors"]["module_errors"], list)
        # Display aliases are present; internal IDs are kept in module_states keys.
        names = {m["id"]: m["name"] for m in data["modules"]}
        self.assertEqual(names["black_core"], "BLACK CORE")
        self.assertEqual(names["forbidden_vault"], "FORBIDDEN VAULT")

    def test_all_main_routes_return_200(self) -> None:
        routes = [
            "/", "/neural-core", "/web-hunter", "/knowledge-vault", "/shadow-memory",
            "/auto-learn", "/deep-reader", "/code-intelligence", "/dark-shield",
            "/dark-evolution", "/ascension-chat", "/ghost-agent", "/simulation-engine",
            "/system-logs", "/settings", "/api/codex/status", "/api/system-status",
        ]
        for route in routes:
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 200, f"{route} returned {resp.status_code}")

    def test_part4_api_input_validation_and_no_secret_fields(self) -> None:
        bad = self.client.get("/api/engine/logs?limit=999999&level=BOGUS&q=%3Cscript%3Ealert(1)%3C/script%3E")
        self.assertEqual(bad.status_code, 200)
        data = bad.get_json()
        self.assertLessEqual(len(data["items"]), 500)
        self.assertNotIn("<script>", bad.get_data(as_text=True))
        events = self.client.get("/api/engine/events?limit=999999&topic=" + "x" * 500)
        self.assertEqual(events.status_code, 200)
        self.assertLessEqual(len(events.get_json()["items"]), 200)
        forbidden = {"api_key", "openrouter_api_key", "password", "secret", "token", "authorization"}

        def walk(obj, path=""):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    self.assertNotIn(k.lower(), forbidden, f"secret-like field {path}{k}")
                    walk(v, path + k + ".")
            elif isinstance(obj, list):
                for item in obj:
                    walk(item, path)

        walk(self.client.get("/api/codex/status").get_json())
        walk(self.client.get("/api/system-status").get_json())

    def test_status_payloads_are_stable_when_engine_running(self) -> None:
        first = self.client.get("/api/system-status").get_json()
        second = self.client.get("/api/system-status").get_json()
        self.assertEqual(first["engine"]["state"], second["engine"]["state"])
        self.assertEqual(first["module_states"], second["module_states"])
        self.assertEqual(first["ok"], second["ok"])


class TestBlackGenesisAssets(unittest.TestCase):
    def test_theme_assets_exist(self) -> None:
        css = Path("static/css/black-genesis.css").read_text(encoding="utf-8")
        js = Path("static/js/black-genesis.js").read_text(encoding="utf-8")
        self.assertIn('html[data-theme="black-genesis"]', css)
        self.assertIn("#8B00FF", css)
        self.assertIn("#00D9FF", css)
        self.assertIn("/api/codex/status", js)
        self.assertIn("/api/engine/logs", js)
        # Read-only terminal: no shell execution APIs
        self.assertNotIn("child_process", js)
        self.assertNotIn("exec(", js)

    def test_base_has_theme_toggle_and_no_secret_exposure(self) -> None:
        html = Path("templates/base.html").read_text(encoding="utf-8")
        self.assertIn("themeGenesisBtn", html)
        self.assertIn("black-genesis.css", html)
        self.assertIn("black-genesis.js", html)
        self.assertIn("state-store.js", html)
        self.assertNotIn("API_KEY", html)
        # state-store.js loads before black-genesis.js
        self.assertLess(html.index("state-store.js"), html.index("black-genesis.js"))

    def test_part2_state_store_and_module_indicators(self) -> None:
        store = Path("static/js/state-store.js").read_text(encoding="utf-8")
        for token in ("/api/system-status", "DNCState", "OFFLINE", "reconnectDelay", "visibilitychange", "moduleStates", "performance"):
            self.assertIn(token, store)
        js = Path("static/js/black-genesis.js").read_text(encoding="utf-8")
        for token in ("window.DNCState", "bg-mod-activity", "bg-mod-error", "has-error", "data-activity"):
            self.assertIn(token, js)
        css = Path("static/css/black-genesis.css").read_text(encoding="utf-8")
        for token in (".bg-mod-activity", ".bg-mod-error", ".bg-core-updated"):
            self.assertIn(token, css)
        # No random metric generation in the state store or BLACK GENESIS script.
        self.assertNotIn("Math.random", store)

    def test_part3_terminal_boot_status_and_log_features(self) -> None:
        js = Path("static/js/black-genesis.js").read_text(encoding="utf-8")
        for line in (
            "INITIALIZING BLACK GENESIS...",
            "CONNECTING TO NEURAL CORE...",
            "LOADING SHADOW ARCHIVE...",
            "ACTIVATING CODEX ENGINE...",
            "SYSTEM STATUS: ONLINE",
            "SYSTEM STATUS: DEGRADED",
            "SYSTEM STATUS: OFFLINE",
            "AWAITING COMMAND...",
        ):
            self.assertIn(line, js)
        # Read-only log view with filters, search, autoscroll and HTML escaping.
        for token in ("/api/engine/logs", "bgTermLevelFilter", "bgTermSearch", "bgTermAutoscroll", "function esc("):
            self.assertIn(token, js)
        self.assertNotIn("eval(", js)
        self.assertNotIn("child_process", js)
        css = Path("static/css/black-genesis.css").read_text(encoding="utf-8")
        for token in (".bg-terminal-output", "#05030B", ".bg-term-line.sys-online", ".bg-term-line.sys-degraded", ".bg-term-line.level-ERROR"):
            self.assertIn(token, css)

    def test_part3_chat_modernization_and_eye_processing(self) -> None:
        js = Path("static/js/ascension-chat.js").read_text(encoding="utf-8")
        for token in (
            "function highlightCode(", "tok tok-", "ac-msg-retry-row", "ac-retry-btn",
            "setChatProcessing", "data-ac-copy-code", "renderMarkdown", "text/event-stream",
        ):
            self.assertIn(token, js)
        # Highlighting escapes every token and never inserts raw code.
        hl_start = js.index("function highlightCode(")
        hl_body = js[hl_start:js.index("function codeBlockHTML(", hl_start)]
        self.assertIn("esc(text)", hl_body)
        self.assertIn("esc(source)", hl_body)
        css = Path("static/css/ascension-chat.css").read_text(encoding="utf-8")
        for token in (".ac-msg.user .ac-msg-bubble", "#B026FF", ".ac-msg.assistant .ac-msg-bubble", "#00D9FF", ".tok-kw", ".tok-str", ".ac-retry-btn"):
            self.assertIn(token, css)
        store = Path("static/js/state-store.js").read_text(encoding="utf-8")
        self.assertIn("setChatProcessing", store)
        self.assertIn("dnc_chat_processing", store)
        genesis = Path("static/js/black-genesis.js").read_text(encoding="utf-8")
        self.assertIn("chatIsProcessing", genesis)

    def test_part4_performance_security_and_mode_toggle(self) -> None:
        core = Path("static/js/core.js").read_text(encoding="utf-8")
        for token in ("LOW PERF MODE", "LOW PERFORMANCE MODE", "document.hidden", "aria-pressed"):
            self.assertIn(token, core)
        js = Path("static/js/black-genesis.js").read_text(encoding="utf-8")
        for token in ("lowPerf", "targetFps", "prefers-reduced-motion", "visibilitychange", "document.hidden", "cleaned", "slice(0, 120)"):
            self.assertIn(token, js)
        css = Path("static/css/black-genesis.css").read_text(encoding="utf-8")
        for token in ('[data-perf="low"]', "prefers-reduced-motion", "contain: layout paint", "backface-visibility"):
            self.assertIn(token, css)
        base = Path("templates/base.html").read_text(encoding="utf-8")
        self.assertIn('id="perfToggleBtn"', base)
        self.assertIn('aria-pressed="false"', base)
        self.assertNotIn("API_KEY", base)
        settings = Path("templates/settings.html").read_text(encoding="utf-8")
        self.assertIn("Low Performance Mode", settings)
        overview = Path("templates/overview.html").read_text(encoding="utf-8")
        self.assertIn('id="bgTermSearch"', overview)
        self.assertIn('maxlength="120"', overview)

    def test_layout_density_pass_markup_and_assets(self) -> None:
        overview = Path("templates/overview.html").read_text(encoding="utf-8")
        for token in (
            'id="bgEntityBadge"', 'id="bgSystemStatus"', 'id="bgModuleCountTitle"',
            'class="bg-status-rail"', 'class="bg-metrics-panel"', 'id="bgMxCpuSpark"',
            'id="bgChatPanel"', 'id="bgChatLog"', 'id="bgChatInput"', 'id="bgChatSend"',
            "DARK_CODEX@genesis:~$", 'id="bgCoreMode"', 'id="bgLearningState"',
            'id="bgProcessingRate"', "Öntanuló", "Kontextuális", "Adaptív", "Moduláris", "Lokális",
            "RENDSZER ÁTTEKINTÉS", "VALÓS IDEJŰ METRIKÁK", "AKTÍV MODULOK",
        ):
            self.assertIn(token, overview)
        # Disk and network are not fabricated: they stay N/A.
        self.assertIn('id="bgMxDiskVal">N/A<', overview)
        self.assertIn('id="bgMxNetVal">N/A<', overview)

        css = Path("static/css/black-genesis.css").read_text(encoding="utf-8")
        for token in (
            "LAYOUT & DENSITY PASS", ".bg-main-grid", ".bg-bottom-grid", ".bg-status-rail",
            ".bg-spark", ".bg-chat-panel", ".bg-chat-bubble", ".bg-term-prompt",
            ".sidebar-system", "grid-template-columns: minmax(0, 0.92fr)",
        ):
            self.assertIn(token, css)
        self.assertEqual(css.count("{"), css.count("}"))

        js = Path("static/js/black-genesis.js").read_text(encoding="utf-8")
        for token in ("renderDensePanels", "renderSpark", "computeRatePerMinute", "bgEntityBadge", "bgSystemStatus", "bgModuleCountTitle"):
            self.assertIn(token, js)

        chat = Path("static/js/bg-chat.js").read_text(encoding="utf-8")
        for token in ("/api/chat/conversations", "/api/chat/model-availability", "stream_url", "textContent", "saved.memory_id"):
            self.assertIn(token, chat)
        self.assertNotIn("Math.random", chat)
        self.assertNotIn("innerHTML", chat)

        base = Path("templates/base.html").read_text(encoding="utf-8")
        self.assertIn("sidebar-system", base)
        self.assertIn("bg-chat.js", base)
        for label in (
            "OVERVIEW", "BLACK CORE", "SHADOW ARCHIVE", "CODEX ENGINE", "OBSIDIAN SHIELD",
            "DEEP VOID", "PHANTOM MATRIX", "NEURAL EVOLUTION", "FORBIDDEN VAULT", "BLACK BOX",
            ">SYSTEM<", "PERFORMANCE", "SETTINGS", "THEMES", "RESET", "SYSTEM INFO",
        ):
            self.assertIn(label, base)

        for token in (
            "v2.0.0 - BLACK GENESIS", "Saját fejlesztésű AI vezérlőközpont",
            "bg-header", "bg-header-actions", "bg-right-panel",
        ):
            self.assertIn(token, overview)

        settings = Path("templates/settings.html").read_text(encoding="utf-8")
        self.assertIn('id="themes"', settings)
        self.assertIn('id="performance"', settings)

    def test_part1_tokens_and_default_theme(self) -> None:
        tokens = Path("static/css/tokens.css").read_text(encoding="utf-8")
        expected = {
            "--bg-primary": "#050508",
            "--bg-secondary": "#0B0714",
            "--panel-bg": "#10091D",
            "--neon-purple": "#8B00FF",
            "--electric-violet": "#B026FF",
            "--cosmic-blue": "#00D9FF",
            "--success-green": "#00FF9C",
            "--critical-red": "#FF1744",
            "--text-primary": "#F5F0FF",
            "--text-secondary": "#A9A0BD",
        }
        for name, value in expected.items():
            self.assertIn(name, tokens)
            self.assertIn(value, tokens)
        # Existing classic tokens must stay intact.
        self.assertIn("--bg-void: #060609", tokens)
        self.assertIn("--font-mono", tokens)
        # Default theme is BLACK GENESIS in markup and JS defaults.
        self.assertIn('data-theme="black-genesis"', Path("templates/base.html").read_text(encoding="utf-8"))
        self.assertIn("theme: 'black-genesis'", Path("static/js/core.js").read_text(encoding="utf-8"))
        # Sharp/minimal corners in BLACK GENESIS (no 12px/999px overrides).
        genesis_css = Path("static/css/black-genesis.css").read_text(encoding="utf-8")
        self.assertNotIn("border-radius: 12px !important", genesis_css)
        self.assertNotIn("border-radius: 999px !important", genesis_css)
        self.assertIn("border-radius: 4px !important", genesis_css)


if __name__ == "__main__":
    unittest.main(verbosity=2)
