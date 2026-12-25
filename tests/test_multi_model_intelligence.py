"""
DARCK NEURAL CORE — Automated Tests for Multi-Model Intelligence (Phase 15)

Covers configuration, model capability registry, usage tracking, and the service
layer (free-only default selection, paid-model gating, automatic free fallback on
model errors, text/vision modality routing).
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import NeuralCoreEngine, CoreConfig
from multi_model_intelligence.adapters import (
    ChatResponse,
    ModelNotAvailableError,
    PaidModelError,
    ProviderUnavailableError,
    TextModelAdapter,
    VisionModelAdapter,
)
from multi_model_intelligence.models import (
    ModelCapability,
    ModelCapabilityRegistry,
    MultiModelConfig,
    PricingTier,
    ProviderType,
    RoutingPolicy,
    UsageTracker,
    load_multi_model_config,
    save_multi_model_config,
)
from multi_model_intelligence.service import MultiModelService


# ---------------------------------------------------------------------------
# Test doubles
# ---------------------------------------------------------------------------

class _FakeAdapter:
    """A controllable provider adapter for deterministic service tests."""

    def __init__(self, provider="fake", should_fail=False, fail_models=None):
        self.provider = provider
        self.should_fail = should_fail
        self.fail_models = set(fail_models or [])
        self.calls = []

    def validate_model(self, model_id, modality):
        # No registry needed for tests; return a synthetic capability.
        from multi_model_intelligence.models import ModelModality
        return ModelCapability(
            model_id=model_id,
            provider=self.provider,
            modality=modality,
            pricing=PricingTier.FREE,
            context_window=4096,
            max_output_tokens=1024,
        )

    def chat(self, request):
        self.calls.append(request)
        if self.should_fail and request.model in self.fail_models:
            raise ProviderUnavailableError(f"provider error for {request.model}")
        return ChatResponse(
            content=f"response from {request.model}",
            model=request.model,
            provider=self.provider,
            modality=request.modality,
            prompt_tokens=5,
            completion_tokens=8,
            raw={},
        )


def _make_service(tmp, allow_paid=False, policy="free_only"):
    cfg = MultiModelConfig(base_dir=tmp, allow_paid_models=allow_paid, default_policy=policy)
    registry = ModelCapabilityRegistry()
    usage = UsageTracker()
    return MultiModelService(
        base_dir=tmp, config=cfg, registry=registry, usage_tracker=usage
    ), registry, usage


# ---------------------------------------------------------------------------
# Config tests
# ---------------------------------------------------------------------------

class TestMultiModelConfig(unittest.TestCase):
    def test_save_load_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "multi_model_intelligence.json"
            cfg = MultiModelConfig(base_dir=tmp, allow_paid_models=True, max_output_tokens=1024)
            save_multi_model_config(cfg, cfg_path)
            self.assertTrue(cfg_path.exists())

            loaded = load_multi_model_config(config_path=cfg_path, base_dir=tmp)
            self.assertTrue(loaded.allow_paid_models)
            self.assertEqual(loaded.max_output_tokens, 1024)
            self.assertEqual(loaded.default_policy, "free_only")

    def test_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            MultiModelConfig(default_policy="bogus").validate()
        with self.assertRaises(ValueError):
            MultiModelConfig(max_request_tokens=100).validate()
        with self.assertRaises(ValueError):
            MultiModelConfig(max_output_tokens=10).validate()
        with self.assertRaises(ValueError):
            MultiModelConfig(request_timeout_s=0.5).validate()
        with self.assertRaises(ValueError):
            MultiModelConfig(max_retries=11).validate()

    def test_public_dict_hides_api_key(self):
        cfg = MultiModelConfig(openrouter_api_key="sk-secret")
        public = cfg.to_public_dict()
        self.assertNotIn("openrouter_api_key", public)
        self.assertTrue(public["openrouter_api_key_configured"])


# ---------------------------------------------------------------------------
# Capability registry tests
# ---------------------------------------------------------------------------

class TestModelCapabilityRegistry(unittest.TestCase):
    def test_register_and_list(self):
        reg = ModelCapabilityRegistry()
        cap = ModelCapability(
            model_id="free-text-1",
            provider="openrouter",
            modality="text",
            pricing="free",
            context_window=4096,
        )
        reg.register(cap)
        self.assertEqual(reg.get("free-text-1").model_id, "free-text-1")
        self.assertEqual(len(reg.list_all()), 1)

    def test_free_vs_paid_split(self):
        reg = ModelCapabilityRegistry()
        reg.register(ModelCapability(model_id="f1", provider="p", modality="text", pricing="free", context_window=4096))
        reg.register(ModelCapability(model_id="p1", provider="p", modality="text", pricing="paid", context_window=4096))
        reg.register(ModelCapability(model_id="f2", provider="p", modality="vision", pricing="free", context_window=2048))

        free_text = [c for c in reg.free_models() if c.modality == "text"]
        self.assertEqual(len(free_text), 1)
        self.assertEqual(free_text[0].model_id, "f1")

        free_vision = [c for c in reg.free_models() if c.modality == "vision"]
        self.assertEqual(len(free_vision), 1)
        self.assertEqual(free_vision[0].model_id, "f2")

        paid = reg.paid_models()
        self.assertEqual(len(paid), 1)
        self.assertEqual(paid[0].model_id, "p1")

    def test_list_by_modality(self):
        reg = ModelCapabilityRegistry()
        reg.register(ModelCapability(model_id="t1", provider="p", modality="text", pricing="free", context_window=4096))
        reg.register(ModelCapability(model_id="v1", provider="p", modality="vision", pricing="free", context_window=2048))
        self.assertEqual(len(reg.list_by_modality("text")), 1)
        self.assertEqual(len(reg.list_by_modality("vision")), 1)

    def test_remove(self):
        reg = ModelCapabilityRegistry()
        reg.register(ModelCapability(model_id="x", provider="p", modality="text", pricing="free", context_window=4096))
        self.assertTrue(reg.remove("x"))
        self.assertFalse(reg.remove("x"))
        self.assertIsNone(reg.get("x"))


# ---------------------------------------------------------------------------
# Usage tracker tests
# ---------------------------------------------------------------------------

class TestUsageTracker(unittest.TestCase):
    def test_record_and_totals(self):
        tracker = UsageTracker()
        tracker.record("m1", prompt_tokens=10, completion_tokens=20)
        tracker.record("m1", prompt_tokens=5, completion_tokens=5, error=True)
        tracker.record("m2", prompt_tokens=3, completion_tokens=7)

        rec = tracker.get("m1")
        self.assertEqual(rec["calls"], 2)
        self.assertEqual(rec["total_tokens"], 40)
        self.assertEqual(rec["errors"], 1)

        totals = tracker.totals()
        self.assertEqual(totals["models"], 2)
        self.assertEqual(totals["calls"], 3)
        self.assertEqual(totals["total_tokens"], 50)
        self.assertEqual(totals["errors"], 1)

    def test_reset(self):
        tracker = UsageTracker()
        tracker.record("m1", prompt_tokens=1, completion_tokens=1)
        tracker.reset()
        self.assertEqual(tracker.totals()["models"], 0)
        self.assertIsNone(tracker.get("m1"))


# ---------------------------------------------------------------------------
# Service: routing, paid gating, free fallback
# ---------------------------------------------------------------------------

class TestServiceRouting(unittest.TestCase):
    def _register_free_models(self, reg):
        reg.register(ModelCapability(model_id="free-text", provider="openrouter", modality="text", pricing="free", context_window=4096))
        reg.register(ModelCapability(model_id="free-text-2", provider="ollama", modality="text", pricing="free", context_window=2048))
        reg.register(ModelCapability(model_id="paid-text", provider="direct", modality="text", pricing="paid", context_window=8192))
        reg.register(ModelCapability(model_id="free-vision", provider="openrouter", modality="vision", pricing="free", context_window=2048))

    def test_default_routes_to_free_model(self):
        svc, reg, usage = _make_service(tempfile.mkdtemp(), allow_paid=False)
        self._register_free_models(reg)
        svc.openrouter_adapter = _FakeAdapter(provider="openrouter")
        svc.ollama_adapter = _FakeAdapter(provider="ollama")

        result = svc.route(messages=[{"role": "user", "content": "hi"}], modality="text")
        self.assertTrue(result["ok"], result)
        self.assertFalse(result.get("fallback_used"))
        self.assertIn(result["model"], ("free-text", "free-text-2"))

    def test_paid_model_rejected_when_disabled(self):
        svc, reg, usage = _make_service(tempfile.mkdtemp(), allow_paid=False)
        self._register_free_models(reg)
        svc.openrouter_adapter = _FakeAdapter(provider="openrouter")
        svc.direct_adapter = _FakeAdapter(provider="direct")

        result = svc.route(messages=[{"role": "user", "content": "hi"}], modality="text", model="paid-text")
        self.assertFalse(result["ok"])
        self.assertIn("Paid", result["error"])

    def test_paid_model_allowed_when_explicitly_permitted(self):
        svc, reg, usage = _make_service(tempfile.mkdtemp(), allow_paid=True)
        self._register_free_models(reg)
        svc.direct_adapter = _FakeAdapter(provider="direct")

        result = svc.route(
            messages=[{"role": "user", "content": "hi"}],
            modality="text",
            model="paid-text",
            allow_paid=True,
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["model"], "paid-text")

    def test_paid_not_loosened_by_request_flag_when_config_disables(self):
        svc, reg, usage = _make_service(tempfile.mkdtemp(), allow_paid=False)
        self._register_free_models(reg)
        svc.direct_adapter = _FakeAdapter(provider="direct")

        result = svc.route(
            messages=[{"role": "user", "content": "hi"}],
            modality="text",
            model="paid-text",
            allow_paid=True,  # request flag cannot loosen config-level prohibition
        )
        self.assertFalse(result["ok"])
        self.assertIn("Paid", result["error"])

    def test_free_fallback_on_model_error(self):
        svc, reg, usage = _make_service(tempfile.mkdtemp(), allow_paid=False)
        self._register_free_models(reg)
        # Primary adapter fails for free-text; ollama adapter succeeds for free-text-2.
        failing = _FakeAdapter(provider="openrouter", should_fail=True, fail_models={"free-text"})
        svc.openrouter_adapter = failing
        svc.ollama_adapter = _FakeAdapter(provider="ollama")

        result = svc.route(messages=[{"role": "user", "content": "hi"}], modality="text", model="free-text")
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["fallback_used"])
        self.assertEqual(result["fallback_from"], "free-text")
        self.assertEqual(result["model"], "free-text-2")

    def test_no_free_fallback_to_paid(self):
        svc, reg, usage = _make_service(tempfile.mkdtemp(), allow_paid=False)
        # Only a paid text model and a failing free model exist.
        reg.register(ModelCapability(model_id="only-free", provider="openrouter", modality="text", pricing="free", context_window=4096))
        reg.register(ModelCapability(model_id="paid-text", provider="direct", modality="text", pricing="paid", context_window=8192))
        failing = _FakeAdapter(provider="openrouter", should_fail=True, fail_models={"only-free"})
        svc.openrouter_adapter = failing
        svc.direct_adapter = _FakeAdapter(provider="direct")

        result = svc.route(messages=[{"role": "user", "content": "hi"}], modality="text", model="only-free")
        self.assertFalse(result["ok"])
        # Must not have fallen back to paid-text.
        self.assertNotIn("paid-text", result.get("tried", []))

    def test_vision_modality_routing(self):
        svc, reg, usage = _make_service(tempfile.mkdtemp(), allow_paid=False)
        reg.register(ModelCapability(model_id="free-vision", provider="openrouter", modality="vision", pricing="free", context_window=2048))
        svc.openrouter_adapter = _FakeAdapter(provider="openrouter")

        result = svc.route(
            messages=[{"role": "user", "content": [{"type": "image", "image": "x"}]}],
            modality="vision",
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["modality"], "vision")

    def test_invalid_modality_rejected(self):
        svc, reg, usage = _make_service(tempfile.mkdtemp())
        result = svc.route(messages=[{"role": "user", "content": "hi"}], modality="audio")
        self.assertFalse(result["ok"])
        self.assertIn("Invalid modality", result["error"])

    def test_usage_recorded_on_success(self):
        svc, reg, usage = _make_service(tempfile.mkdtemp(), allow_paid=False)
        self._register_free_models(reg)
        svc.openrouter_adapter = _FakeAdapter(provider="openrouter")

        svc.route(messages=[{"role": "user", "content": "hi"}], modality="text")
        totals = usage.totals()
        self.assertEqual(totals["calls"], 1)
        self.assertGreater(totals["total_tokens"], 0)

    def test_unknown_model_rejected(self):
        svc, reg, usage = _make_service(tempfile.mkdtemp(), allow_paid=False)
        result = svc.route(messages=[{"role": "user", "content": "hi"}], modality="text", model="does-not-exist")
        self.assertFalse(result["ok"])

    def test_status(self):
        svc, reg, usage = _make_service(tempfile.mkdtemp())
        st = svc.status()
        self.assertTrue(st["ok"])
        self.assertEqual(st["phase"], "15")
        self.assertTrue(st["free_only_default"])
        self.assertFalse(st["allow_paid_models"])


# ---------------------------------------------------------------------------
# Engine integration test
# ---------------------------------------------------------------------------

class TestEngineIntegration(unittest.TestCase):
    def test_module_starts_via_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = NeuralCoreEngine(config=CoreConfig(base_dir=tmp, disabled_modules=[]))
            st = engine.start()
            try:
                states = {m["name"]: m["state"] for m in st["modules"]["items"]}
                self.assertEqual(states.get("multi_model_intelligence"), "operational")
                self.assertIsNotNone(engine.multi_model_intelligence)
                self.assertTrue(engine.multi_model_intelligence.status()["free_only_default"])
            finally:
                engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
