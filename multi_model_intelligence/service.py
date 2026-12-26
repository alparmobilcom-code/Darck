"""
DARCK NEURAL CORE — Multi-Model Intelligence service (Phase 15)

Provider-agnostic model routing:
  * OpenRouter, direct AI APIs, and local Ollama adapters
  * Separate text and vision model adapters
  * Free-only default selection with automatic free fallback on model errors
  * Paid models strictly disabled unless explicitly permitted (allow_paid_models)
  * Model capability registry and per-model token/call usage tracking
  * No external network calls are made by this module itself; live HTTP clients
    are pluggable through the service layer.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.event_bus import EventBus
from core.logging_system import StructuredLogger

from .adapters import (
    BaseAdapter,
    ChatResponse,
    DirectAdapter,
    ModelNotAvailableError,
    OllamaAdapter,
    OpenRouterAdapter,
    PaidModelError,
    ProviderUnavailableError,
    TextModelAdapter,
    VisionModelAdapter,
)
from .models import (
    ModelCapability,
    ModelCapabilityRegistry,
    ModelModality,
    MultiModelConfig,
    PricingTier,
    ProviderType,
    RoutingPolicy,
    UsageTracker,
    utc_now_iso,
)


class MultiModelService:
    """Provider-agnostic model routing service."""

    def __init__(
        self,
        base_dir: str,
        config: Optional[MultiModelConfig] = None,
        registry: Optional[ModelCapabilityRegistry] = None,
        usage_tracker: Optional[UsageTracker] = None,
        logger: Optional[StructuredLogger] = None,
        event_bus: Optional[EventBus] = None,
        openrouter_adapter: Optional[BaseAdapter] = None,
        direct_adapter: Optional[BaseAdapter] = None,
        ollama_adapter: Optional[BaseAdapter] = None,
    ) -> None:
        self.config = config or MultiModelConfig()
        self.config.validate()
        self.base_dir = base_dir
        self.workspace_dir = self.config.resolved_workspace_dir()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

        self._registry = registry if registry is not None else ModelCapabilityRegistry()
        self._usage = usage_tracker if usage_tracker is not None else UsageTracker()
        self.logger = logger
        self.event_bus = event_bus

        # Provider adapters (may be None if not configured / no live client).
        self.openrouter_adapter = openrouter_adapter
        self.direct_adapter = direct_adapter
        self.ollama_adapter = ollama_adapter

        # Modality adapters lazily built once provider adapters exist.
        self._text_adapter: Optional[TextModelAdapter] = None
        self._vision_adapter: Optional[VisionModelAdapter] = None

    # -- Logging / events ----------------------------------------------------

    def _log(self, level: str, message: str, error: Optional[BaseException] = None, **ctx: Any) -> None:
        if self.logger is not None:
            self.logger.log(level, "multi_model_intelligence", message, context=ctx, error=error)

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        if self.event_bus is not None:
            try:
                self.event_bus.publish(topic, payload, source="multi_model_intelligence")
            except Exception:
                pass

    def close(self) -> None:
        self._usage.reset()

    # -- Status --------------------------------------------------------------

    def status(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "phase": "15",
            "display_name": "Multi-Model Intelligence",
            "category": "intelligence",
            "policy": self.config.default_policy,
            "allow_paid_models": self.config.allow_paid_models,
            "free_only_default": self.config.default_policy == RoutingPolicy.FREE_ONLY.value,
            "providers": {
                "openrouter": {
                    "configured": bool(self.config.openrouter_api_key),
                    "base_url": self.config.openrouter_base_url,
                },
                "direct": self.direct_adapter is not None,
                "ollama": self.ollama_adapter is not None,
            },
            "default_text_model": getattr(self._text_adapter, "default_model", None),
            "default_vision_model": getattr(self._vision_adapter, "default_model", None),
            "active_model": self.config.active_model,
            "registry": self._registry.to_dict(),
            "usage": self._usage.totals(),
            "config": self.config.to_public_dict(),
        }

    # -- Capability registry ------------------------------------------------

    def register_capability(self, capability: ModelCapability) -> Dict[str, Any]:
        """Register a model capability in the registry."""
        self._registry.register(capability)
        self._log("INFO", "capability_registered", model_id=capability.model_id, provider=capability.provider)
        self._emit("multi_model.capability_registered", capability.to_dict())
        return {"ok": True, "capability": capability.to_dict()}

    def register_capabilities(self, capabilities: List[ModelCapability]) -> Dict[str, Any]:
        for cap in capabilities:
            self._registry.register(cap)
        self._log("INFO", "capabilities_registered", count=len(capabilities))
        return {"ok": True, "count": len(capabilities)}

    def list_capabilities(
        self,
        modality: Optional[str] = None,
        pricing: Optional[str] = None,
    ) -> Dict[str, Any]:
        mods = [c.to_dict() for c in self._registry.list_all()]
        if modality:
            mods = [m for m in mods if m["modality"] == modality]
        if pricing:
            mods = [m for m in mods if m["pricing"] == pricing]
        return {"ok": True, "models": mods, "count": len(mods)}

    def get_capability(self, model_id: str) -> Dict[str, Any]:
        cap = self._registry.get(model_id)
        if cap is None:
            return {"ok": False, "error": f"Model '{model_id}' not registered."}
        return {"ok": True, "capability": cap.to_dict()}

    # -- Usage tracking ------------------------------------------------------

    def get_usage(self, model_id: Optional[str] = None) -> Dict[str, Any]:
        if model_id:
            rec = self._usage.get(model_id)
            return {"ok": True, "usage": rec} if rec else {"ok": False, "error": f"No usage recorded for '{model_id}'."}
        return {"ok": True, "usage": self._usage.list_all(), "totals": self._usage.totals()}

    # -- Paid gating ---------------------------------------------------------

    def _is_paid(self, model_id: str) -> bool:
        cap = self._registry.get(model_id)
        return cap is not None and cap.pricing == PricingTier.PAID

    def _enforce_paid_gating(self, model_id: str) -> None:
        if self._is_paid(model_id) and not self.config.allow_paid_models:
            raise PaidModelError(
                f"Paid model '{model_id}' is disabled. Set allow_paid_models=true to permit paid models."
            )

    # -- Routing -------------------------------------------------------------

    def _resolve_provider(self, model_id: str) -> BaseAdapter:
        cap = self._registry.get(model_id)
        provider = cap.provider if cap else None
        if provider == ProviderType.OPENROUTER.value:
            if self.openrouter_adapter is None:
                raise ProviderUnavailableError(f"OpenRouter adapter is not configured for model '{model_id}'.")
            return self.openrouter_adapter
        if provider == ProviderType.DIRECT.value:
            if self.direct_adapter is None:
                raise ProviderUnavailableError(f"Direct adapter is not configured for model '{model_id}'.")
            return self.direct_adapter
        if provider == ProviderType.OLLAMA.value:
            if self.ollama_adapter is None:
                raise ProviderUnavailableError(f"Ollama adapter is not configured for model '{model_id}'.")
            return self.ollama_adapter
        raise ProviderUnavailableError(f"No provider adapter available for model '{model_id}' (provider={provider}).")

    def _free_fallback(
        self,
        modality: ModelModality,
        exclude_model: Optional[str] = None,
    ) -> Optional[ModelCapability]:
        """Select a free model of the given modality as fallback (excludes a failed model)."""
        candidates = self._registry.free_models(modality=modality)
        if exclude_model:
            candidates = [c for c in candidates if c.model_id != exclude_model]
        if not candidates:
            return None
        # Prefer models with fewer recorded errors; stable ordering by model_id.
        usage = {u["model_id"]: u for u in self._usage.list_all()}
        candidates.sort(key=lambda c: (usage.get(c.model_id, {}).get("errors", 0), c.model_id))
        return candidates[0]

    def route(
        self,
        messages: List[Dict[str, Any]],
        modality: str = "text",
        model: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        json_mode: bool = False,
        prefer_free: Optional[bool] = None,
        allow_paid: Optional[bool] = None,
        actor: str = "operator",
    ) -> Dict[str, Any]:
        """Route a chat request to the best available model.

        Behavior:
          * default_policy=free_only -> free models preferred; paid models rejected
            unless allow_paid_models=True at config level (or allow_paid=True here).
          * On provider/model error, automatically fall back to another free model
            of the same modality (never silently upgrade to a paid model).
        """
        try:
            mod = ModelModality(modality)
        except ValueError:
            return {"ok": False, "error": f"Invalid modality '{modality}'. Use 'text' or 'vision'."}

        # Resolve effective paid permission: config gate is the authority; request
        # flag can only tighten, never loosen, the config-level prohibition.
        effective_allow_paid = bool(self.config.allow_paid_models) and bool(allow_paid) if allow_paid is not None else bool(self.config.allow_paid_models)
        prefer_free_flag = self.config.default_policy == RoutingPolicy.FREE_ONLY.value if prefer_free is None else bool(prefer_free)

        # Determine candidate model.
        candidate_model = model
        tried: List[str] = []

        def attempt(mid: str) -> ChatResponse:
            self._enforce_paid_gating(mid)
            adapter = self._resolve_provider(mid)
            modality_adapter = self._modality_adapter(adapter, mod)
            if modality_adapter is None:
                raise ModelNotAvailableError(
                    f"No {mod.value} adapter available for provider '{adapter.provider}'."
                )
            cap = modality_adapter.provider_adapter.validate_model(mid, mod)
            effective_max = max_tokens if max_tokens is not None else min(
                self.config.max_output_tokens, cap.max_output_tokens
            )
            if mod == ModelModality.VISION:
                return modality_adapter.chat(
                    messages,
                    model=mid,
                    max_tokens=effective_max,
                    temperature=temperature,
                    json_mode=json_mode,
                )
            return modality_adapter.chat(
                messages,
                model=mid,
                max_tokens=effective_max,
                temperature=temperature,
                tools=tools,
                json_mode=json_mode,
            )

        last_error: Optional[str] = None

        # First attempt: requested model (or best free default).
        if not candidate_model:
            # No model specified: pick the best free default for the modality.
            candidate_model = self._select_default(mod)
            if candidate_model is None:
                return {
                    "ok": False,
                    "error": f"No free {mod.value} model registered for default routing.",
                }

        tried.append(candidate_model)
        try:
            response = attempt(candidate_model)
            self._usage.record(
                candidate_model,
                response.prompt_tokens,
                response.completion_tokens,
                error=False,
            )
            self._log("INFO", "model_call_ok", model=candidate_model, modality=mod.value, provider=response.provider)
            self._emit("multi_model.call_ok", {"model": candidate_model, "modality": mod.value, "provider": response.provider})
            return {
                "ok": True,
                "model": response.model,
                "provider": response.provider,
                "modality": response.modality.value,
                "content": response.content,
                "prompt_tokens": response.prompt_tokens,
                "completion_tokens": response.completion_tokens,
                "raw": response.raw,
                "fallback_used": False,
            }
        except PaidModelError as exc:
            # Paid model explicitly rejected by policy; do NOT fall back to paid
            # or silently substitute a free model. Report the policy rejection.
            last_error = str(exc)
            self._log("WARN", "paid_model_rejected", model=candidate_model, error=exc)
            self._usage.record(candidate_model, error=True)
            return {
                "ok": False,
                "error": last_error,
                "model": candidate_model,
                "modality": mod.value,
                "tried": tried,
                "fallback_used": False,
            }
        except (ModelNotAvailableError, ProviderUnavailableError) as exc:
            last_error = str(exc)
            self._log("WARN", "model_call_failed", model=candidate_model, error=exc)

        # Automatic free fallback on model/provider error (never to a paid model).
        if prefer_free_flag:
            fallback = self._free_fallback(mod, exclude_model=candidate_model)
            if fallback is not None and fallback.model_id not in tried:
                tried.append(fallback.model_id)
                try:
                    response = attempt(fallback.model_id)
                    self._usage.record(
                        fallback.model_id,
                        response.prompt_tokens,
                        response.completion_tokens,
                        error=False,
                    )
                    self._log(
                        "INFO",
                        "free_fallback_ok",
                        original=candidate_model,
                        fallback=fallback.model_id,
                        modality=mod.value,
                    )
                    self._emit(
                        "multi_model.free_fallback",
                        {"original": candidate_model, "fallback": fallback.model_id, "modality": mod.value},
                    )
                    return {
                        "ok": True,
                        "model": response.model,
                        "provider": response.provider,
                        "modality": response.modality.value,
                        "content": response.content,
                        "prompt_tokens": response.prompt_tokens,
                        "completion_tokens": response.completion_tokens,
                        "raw": response.raw,
                        "fallback_used": True,
                        "fallback_from": candidate_model,
                        "error": last_error,
                    }
                except (PaidModelError, ModelNotAvailableError, ProviderUnavailableError) as exc:
                    last_error = f"{last_error}; fallback {fallback.model_id} failed: {exc}"
                    self._usage.record(fallback.model_id, error=True)

        # Record the error on the original model.
        self._usage.record(candidate_model, error=True)
        self._log("ERROR", "model_call_error", model=candidate_model, modality=mod.value, error=last_error)
        return {
            "ok": False,
            "error": last_error or "Model call failed.",
            "model": candidate_model,
            "modality": mod.value,
            "tried": tried,
            "fallback_used": False,
        }

    # -- Helpers -------------------------------------------------------------

    def _modality_adapter(self, adapter: BaseAdapter, mod: ModelModality):
        if mod == ModelModality.TEXT:
            if self._text_adapter is None:
                self._text_adapter = TextModelAdapter(adapter)
            return self._text_adapter
        if mod == ModelModality.VISION:
            if self._vision_adapter is None:
                self._vision_adapter = VisionModelAdapter(adapter)
            return self._vision_adapter
        return None

    def _select_default(self, mod: ModelModality) -> Optional[str]:
        """Pick the best free model for a modality as the default (fewest errors)."""
        candidates = self._registry.free_models(modality=mod)
        if not candidates:
            return None
        usage = {u["model_id"]: u for u in self._usage.list_all()}
        candidates.sort(key=lambda c: (usage.get(c.model_id, {}).get("errors", 0), c.model_id))
        return candidates[0].model_id

    def set_default_text_model(self, model_id: str) -> Dict[str, Any]:
        cap = self._registry.get(model_id)
        if cap is None or cap.modality != ModelModality.TEXT.value:
            return {"ok": False, "error": f"Model '{model_id}' is not a registered text model."}
        self._ensure_text_adapter_for(cap.provider)
        assert self._text_adapter is not None
        self._text_adapter.default_model = model_id
        self._log("INFO", "default_text_model_set", model=model_id)
        return {"ok": True, "default_text_model": model_id}

    def set_default_vision_model(self, model_id: str) -> Dict[str, Any]:
        cap = self._registry.get(model_id)
        if cap is None or cap.modality != ModelModality.VISION.value:
            return {"ok": False, "error": f"Model '{model_id}' is not a registered vision model."}
        self._ensure_vision_adapter_for(cap.provider)
        assert self._vision_adapter is not None
        self._vision_adapter.default_model = model_id
        self._log("INFO", "default_vision_model_set", model=model_id)
        return {"ok": True, "default_vision_model": model_id}

    def _ensure_text_adapter_for(self, provider: str) -> None:
        adapter = self._provider_for(provider)
        if adapter is None:
            return
        if self._text_adapter is None or self._text_adapter.provider_adapter is not adapter:
            self._text_adapter = TextModelAdapter(adapter)

    def _ensure_vision_adapter_for(self, provider: str) -> None:
        adapter = self._provider_for(provider)
        if adapter is None:
            return
        if self._vision_adapter is None or self._vision_adapter.provider_adapter is not adapter:
            self._vision_adapter = VisionModelAdapter(adapter)

    def _provider_for(self, provider: str) -> Optional[BaseAdapter]:
        if provider == ProviderType.OPENROUTER.value:
            return self.openrouter_adapter
        if provider == ProviderType.DIRECT.value:
            return self.direct_adapter
        if provider == ProviderType.OLLAMA.value:
            return self.ollama_adapter
        return None

    def set_policy(self, policy: str, allow_paid: Optional[bool] = None) -> Dict[str, Any]:
        if policy not in (p.value for p in RoutingPolicy):
            return {"ok": False, "error": f"Invalid policy '{policy}'. Use free_only or permissive."}
        self.config.default_policy = policy
        if allow_paid is not None:
            self.config.allow_paid_models = bool(allow_paid)
        self._log("INFO", "policy_changed", policy=policy, allow_paid=self.config.allow_paid_models)
        return {
            "ok": True,
            "policy": self.config.default_policy,
            "allow_paid_models": self.config.allow_paid_models,
        }


__all__ = [
    "MultiModelService",
]
