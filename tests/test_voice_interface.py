"""
DARCK NEURAL CORE — Voice Interface Unit Tests (Phase 17)

Covers config validation, STT/TTS availability hooks, microphone permission gating,
speech stop control, audio settings, and engine integration.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import NeuralCoreEngine, CoreConfig
from voice_interface import (
    VoiceConfig,
    VoiceService,
    load_voice_config,
    save_voice_config,
    stt_available,
    tts_available,
)


class TestVoiceConfig(unittest.TestCase):
    def test_save_load_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "voice_interface.json"
            cfg = VoiceConfig(base_dir=tmp, tts_rate=200, tts_volume=0.8)
            save_voice_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())
            loaded = load_voice_config(config_path=cfg_path, base_dir=tmp)
            self.assertEqual(loaded.tts_rate, 200)
            self.assertEqual(loaded.tts_volume, 0.8)
            self.assertEqual(loaded.language, "hu-HU")

    def test_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            VoiceConfig(tts_rate=10).validate()
        with self.assertRaises(ValueError):
            VoiceConfig(tts_rate=500).validate()
        with self.assertRaises(ValueError):
            VoiceConfig(tts_volume=1.5).validate()
        with self.assertRaises(ValueError):
            VoiceConfig(tts_volume=-0.1).validate()
        with self.assertRaises(ValueError):
            VoiceConfig(language="").validate()

    def test_public_dict_includes_availability(self):
        cfg = VoiceConfig()
        public = cfg.to_public_dict()
        self.assertIn("stt_available", public)
        self.assertIn("tts_available", public)
        self.assertEqual(public["language"], "hu-HU")

    def test_default_language_is_hu_hu(self):
        cfg = VoiceConfig()
        self.assertEqual(cfg.language, "hu-HU")


class TestVoiceService(unittest.TestCase):
    def _make_service(self, tmp):
        cfg = VoiceConfig(base_dir=tmp)
        return VoiceService(base_dir=tmp, config=cfg)

    def test_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            st = svc.status()
            self.assertTrue(st["ok"])
            self.assertEqual(st["phase"], "17")
            self.assertEqual(st["language"], "hu-HU")
            self.assertFalse(st["microphone_permitted"])
            self.assertFalse(st["speech_active"])
            svc.close()

    def test_microphone_gating(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            # Without permission, listen should fail
            result = svc.listen()
            self.assertFalse(result["ok"])
            self.assertIn("permission", result["error"].lower())
            # Grant permission
            grant = svc.grant_microphone_permission(True)
            self.assertTrue(grant["ok"])
            self.assertTrue(grant["microphone_permitted"])
            self.assertTrue(svc.status()["microphone_permitted"])
            # Revoke
            revoke = svc.grant_microphone_permission(False)
            self.assertFalse(revoke["microphone_permitted"])
            svc.close()

    def test_listen_without_stt_lib(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            svc.grant_microphone_permission(True)
            result = svc.listen()
            # STT lib not installed in test env
            self.assertFalse(result["ok"])
            svc.close()

    def test_speak_without_tts_lib(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.speak("Hello")
            # TTS lib not installed in test env
            self.assertFalse(result["ok"])
            svc.close()

    def test_stop_speech(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.stop_speech()
            self.assertTrue(result["ok"])
            self.assertFalse(result["speech_active"])
            self.assertFalse(svc.status()["speech_active"])
            svc.close()

    def test_update_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.update_settings(language="en-US", tts_rate=200, tts_volume=0.5)
            self.assertTrue(result["ok"])
            self.assertEqual(svc.config.language, "en-US")
            self.assertEqual(svc.config.tts_rate, 200)
            self.assertEqual(svc.config.tts_volume, 0.5)
            # Invalid settings rejected
            bad = svc.update_settings(tts_rate=10)
            self.assertFalse(bad["ok"])
            bad2 = svc.update_settings(tts_volume=2.0)
            self.assertFalse(bad2["ok"])
            svc.close()

    def test_list_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            svc.grant_microphone_permission(True)
            events = svc.list_events()
            self.assertIsInstance(events, list)
            self.assertGreater(len(events), 0)
            svc.close()

    def test_chat_with_voice_no_chat(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._make_service(tmp)
            result = svc.chat_with_voice("hello")
            self.assertFalse(result["ok"])
            self.assertIn("not available", result["error"].lower())
            svc.close()


class TestEngineIntegration(unittest.TestCase):
    def test_module_starts_via_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = NeuralCoreEngine(config=CoreConfig(base_dir=tmp, disabled_modules=[]))
            st = engine.start()
            try:
                states = {m["name"]: m["state"] for m in st["modules"]["items"]}
                self.assertEqual(states.get("voice_interface"), "operational")
                self.assertIsNotNone(engine.voice_interface)
                self.assertEqual(engine.voice_interface.status()["language"], "hu-HU")
            finally:
                engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
EOF
echo "test file created"