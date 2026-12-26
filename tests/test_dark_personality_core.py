"""
DARCK NEURAL CORE — Dark Personality Core Unit Tests (Phase 06)
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import NeuralCoreEngine, CoreConfig
from dark_personality_core import (
    PersonalityConfig,
    PersonalityService,
    CONSCIOUSNESS_DISCLAIMER,
    load_personality_config,
    save_personality_config,
    VALID_MODES,
)


class TestPersonalityConfig(unittest.TestCase):
    def test_save_load_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "dark_personality_core.json"
            cfg = PersonalityConfig(
                base_dir=tmp,
                default_mode="technical",
                available_modes=["professional", "technical"],
                max_context_entries=50,
                context_ttl_seconds=3600,
                no_consciousness_claims=True,
                hungarian_support=False,
            )
            save_personality_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())
            loaded = load_personality_config(config_path=cfg_path, base_dir=tmp)
            self.assertEqual(loaded.default_mode, "technical")
            self.assertEqual(loaded.available_modes, ["professional", "technical"])
            self.assertEqual(loaded.max_context_entries, 50)
            self.assertEqual(loaded.context_ttl_seconds, 3600)
            self.assertTrue(loaded.no_consciousness_claims)
            self.assertFalse(loaded.hungarian_support)

    def test_validation_rejects_invalid_mode(self):
        with self.assertRaises(ValueError):
            PersonalityConfig(default_mode="invalid_mode").validate()

    def test_validation_rejects_empty_available_modes(self):
        with self.assertRaises(ValueError):
            PersonalityConfig(default_mode="professional", available_modes=[]).validate()

    def test_validation_rejects_mode_not_in_available(self):
        with self.assertRaises(ValueError):
            PersonalityConfig(default_mode="casual", available_modes=["professional"]).validate()

    def test_public_dict(self):
        cfg = PersonalityConfig()
        public = cfg.to_public_dict()
        self.assertIn("default_mode", public)
        self.assertIn("available_modes", public)
        self.assertIn("no_consciousness_claims", public)
        self.assertIn("hungarian_support", public)


class TestPersonalityService(unittest.TestCase):
    def _make_service(self, tmp):
        cfg = PersonalityConfig(base_dir=tmp)
        return PersonalityService(base_dir=tmp, config=cfg)

    def test_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            st = svc.status()
            self.assertTrue(st["ok"])
            self.assertEqual(st["phase"], "06")
            self.assertEqual(st["display_name"], "Dark Personality Core")
            self.assertTrue(st["no_consciousness_claims"])
            self.assertIsNotNone(st["disclaimer"])
            svc.close()

    def test_disclaimer_no_consciousness_claims(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            disc = svc.disclaimer()
            self.assertIn("consciousness", disc.lower())
            self.assertIn("no claims", disc.lower())
            svc.close()

    def test_list_available_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            modes = svc.list_available_modes()
            self.assertTrue(modes["ok"])
            self.assertIn("professional", modes["available_modes"])
            self.assertIn("technical", modes["available_modes"])
            self.assertIn("casual", modes["available_modes"])
            self.assertEqual(modes["default_mode"], "professional")
            svc.close()

    def test_create_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            ctx = svc.create_context(session_id="sess_1", mode="technical", language="hu")
            self.assertTrue(ctx["ok"])
            self.assertIsNotNone(ctx["context_id"])
            self.assertEqual(ctx["session_id"], "sess_1")
            self.assertEqual(ctx["mode"], "technical")
            self.assertEqual(ctx["language"], "hu")
            self.assertEqual(ctx["entry_count"], 0)
            # Retrieve it
            info = svc.get_context_info(ctx["context_id"])
            self.assertTrue(info["ok"])
            self.assertEqual(info["mode"], "technical")
            svc.close()

    def test_create_context_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            ctx = svc.create_context(session_id="sess_2")
            self.assertTrue(ctx["ok"])
            self.assertEqual(ctx["mode"], "professional")
            self.assertEqual(ctx["language"], "en")
            svc.close()

    def test_create_context_invalid_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.create_context(session_id="sess_3", mode="invalid")
            self.assertFalse(result["ok"])
            self.assertIn("Invalid mode", result["error"])
            svc.close()

    def test_create_context_invalid_language(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.create_context(session_id="sess_4", language="xx")
            self.assertFalse(result["ok"])
            self.assertIn("Unsupported language", result["error"])
            svc.close()

    def test_set_and_get_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            ctx = svc.create_context(session_id="sess_5", mode="professional")
            changed = svc.set_mode(ctx["context_id"], "technical", actor="user")
            self.assertTrue(changed["ok"])
            self.assertTrue(changed["changed"])
            self.assertEqual(changed["mode"], "technical")
            self.assertEqual(changed["previous_mode"], "professional")
            current = svc.get_mode(ctx["context_id"])
            self.assertEqual(current["mode"], "technical")
            svc.close()

    def test_set_mode_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            ctx = svc.create_context(session_id="sess_6")
            result = svc.set_mode(ctx["context_id"], "invalid_mode")
            self.assertFalse(result["ok"])
            self.assertIn("Invalid mode", result["error"])
            svc.close()

    def test_set_mode_nonexistent_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.set_mode("ctx_nonexistent", "casual")
            self.assertFalse(result["ok"])
            self.assertIn("not found", result["error"])
            svc.close()

    def test_render_message_professional_en(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            ctx = svc.create_context(session_id="sess_7", mode="professional", language="en")
            result = svc.render_message(ctx["context_id"], "Hello there.", role="assistant")
            self.assertTrue(result["ok"])
            self.assertIn("Dear user,", result["content"])
            self.assertEqual(result["mode"], "professional")
            self.assertEqual(result["language"], "en")
            self.assertIsNotNone(result["disclaimer"])
            svc.close()

    def test_render_message_technical_hu(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            ctx = svc.create_context(session_id="sess_8", mode="technical", language="hu")
            result = svc.render_message(ctx["context_id"], "Szia.", role="assistant")
            self.assertTrue(result["ok"])
            self.assertIn("Technikai részletek:", result["content"])
            self.assertEqual(result["mode"], "technical")
            self.assertEqual(result["language"], "hu")
            svc.close()

    def test_render_message_casual_en(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            ctx = svc.create_context(session_id="sess_9", mode="casual", language="en")
            result = svc.render_message(ctx["context_id"], "Howdy.", role="assistant")
            self.assertTrue(result["ok"])
            self.assertIn("Hi!", result["content"])
            self.assertEqual(result["mode"], "casual")
            svc.close()

    def test_context_continuity_entry_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            ctx = svc.create_context(session_id="sess_10")
            svc.render_message(ctx["context_id"], "First message.", role="assistant")
            svc.render_message(ctx["context_id"], "Second message.", role="user")
            info = svc.get_context_info(ctx["context_id"])
            self.assertEqual(info["entry_count"], 2)
            svc.close()

    def test_get_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            ctx = svc.create_context(session_id="sess_11")
            svc.render_message(ctx["context_id"], "Hello", role="assistant")
            svc.render_message(ctx["context_id"], "Hi back", role="user")
            msgs = svc.get_messages(ctx["context_id"])
            self.assertEqual(len(msgs), 2)
            self.assertEqual(msgs[0]["role"], "assistant")
            self.assertEqual(msgs[1]["role"], "user")
            svc.close()

    def test_list_contexts(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            svc.create_context(session_id="sess_12")
            svc.create_context(session_id="sess_13")
            contexts = svc.list_contexts()
            self.assertGreaterEqual(len(contexts), 2)
            svc.close()

    def test_render_message_nonexistent_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.render_message("ctx_nonexistent", "Hello")
            self.assertFalse(result["ok"])
            self.assertIn("not found", result["error"])
            svc.close()

    def test_cleanup_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = PersonalityConfig(base_dir=tmp, context_ttl_seconds=60)
            svc = PersonalityService(base_dir=tmp, config=cfg)
            ctx = svc.create_context(session_id="sess_14")
            removed = svc.cleanup_stale()
            self.assertTrue(removed["ok"])
            self.assertIn("removed", removed)
            svc.close()

    def test_valid_modes_constant(self):
        self.assertEqual(VALID_MODES, ("professional", "technical", "casual"))

    def test_no_consciousness_claims_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = PersonalityConfig(base_dir=tmp, no_consciousness_claims=False)
            svc = PersonalityService(base_dir=tmp, config=cfg)
            st = svc.status()
            self.assertFalse(st["no_consciousness_claims"])
            self.assertIsNone(st["disclaimer"])
            ctx = svc.create_context(session_id="sess_15")
            result = svc.render_message(ctx["context_id"], "Hello")
            self.assertIsNone(result["disclaimer"])
            svc.close()


class TestEngineIntegration(unittest.TestCase):
    def test_module_starts_via_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = NeuralCoreEngine(config=CoreConfig(base_dir=tmp, disabled_modules=[]))
            st = engine.start()
            try:
                states = {m["name"]: m["state"] for m in st["modules"]["items"]}
                self.assertEqual(states.get("dark_personality_core"), "operational")
                self.assertIsNotNone(engine.dark_personality_core)
                self.assertEqual(engine.dark_personality_core.status()["phase"], "06")
            finally:
                engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
