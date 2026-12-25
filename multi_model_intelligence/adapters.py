"""
DARCK NEURAL CORE — Multi-Model Intelligence adapters (Phase 15)

Provider-agnostic chat/completion adapters for OpenRouter, direct AI APIs, and
local Ollama. Separate text and vision model adapters. Adapters perform no
real I/O unless explicitly invoked; they are designed to be constructed and
tested without live credentials or network access.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .models import (
    ModelCapability,
    ModelModality,
    PricingTier,
    ProviderType,
    utc_now_iso,
)


class ProviderUnavailableError(RuntimeError):
    """Raised when a provider cannot be reached or is misconfigured."""


class ModelNotAvailableError(RuntimeError):
    """Raised when a requested model is not usable for a given modality."""


class PaidModelError(RuntimeError):
    """Raised when a paid model is requested but paid models are disabled."""


@dataclass
class ChatRequest:
    """Normalized chat request routed through any adapter."""

    messages: List[Dict[str, Any]]
    model: str
    modality: ModelModality = ModelModality.TEXT
    max_tokens: Optional[int] = None
    temperature: Optional[float] = None
    tools: Optional[List[Dict[str, Any]]] = None
    json_mode: bool = False


@dataclass
class ChatResponse:
    """Normalized chat response from any adapter."""

    content: str
    model: str
    provider: str
    modality: ModelModality
    prompt_tokens: int = 0
    completion_tokens: int = 0
    raw: Dict[str, Any] = field(default_factory=dict)


class BaseAdapter:
    """Base class for model adapters. Subclasses implement `_chat`."""

    def __init__(
        self,
        provider: str,
        registry=None,
        max_retries: int = 2,
        request_timeout_s: float = 30.0,
    ) -> None:
        self.provider = provider
        self.registry = registry
        self.max_retries = max_retries
        self.request_timeout_s = request_timeout_s

    def capability_for(self, model_id: str) -> Optional[ModelCapability]:
        if self.registry is None:
            return None
        return self.registry.get(model_id)

    def validate_model(self, model_id: str, modality: ModelModality) -> ModelCapability:
        cap = self.capability_for(model_id)
        if cap is None:
            raise ModelNotAvailableError(
                f"Model '{model_id}' is not registered in the capability registry."
            )
        if cap.modality != modality:
            raise ModelNotAvailableError(
                f"Model '{model_id}' is a {cap.modality.value} model, not {modality.value}."
            )
        return cap

    def chat(self, request: ChatRequest) -> ChatResponse:
        """Execute a chat request with retry on provider errors."""
        last_error: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                return self._chat(request)
            except ProviderUnavailableError as exc:
                last_error = exc
                continue
        if last_error is not None:
            raise last_error
        raise ProviderUnavailableError(f"{self.provider}: request failed after {self.max_retries} attempts")

    def _chat(self, request: ChatRequest) -> ChatResponse:  # pragma: no cover - abstract
        raise NotImplementedError()


class OpenRouterAdapter(BaseAdapter):
    """OpenRouter provider adapter (provider-agnostic model marketplace)."""

    def __init__(
        self,
        api_key: Optional[str],
        base_url: str = "https://openrouter.ai/api/v1",
        registry=None,
        max_retries: int = 2,
        request_timeout_s: float = 30.0,
    ) -> None:
        super().__init__(
            provider="openrouter",
            registry=registry,
            max_retries=max_retries,
            request_timeout_s=request_timeout_s,
        )
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "HTTP-Referer": "https://local.darck.core",
            "X-Title": "DARCK NEURAL CORE",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _chat(self, request: ChatRequest) -> ChatResponse:
        # Real network I/O is intentionally deferred; this adapter is
        # constructed/tested without credentials. A concrete HTTP client is
        # injected by the service layer when live routing is enabled.
        raise ProviderUnavailableError(
            "OpenRouter live HTTP client is not configured. Register an HTTP client "
            "through the service layer to enable live OpenRouter calls."
        )


class DirectAdapter(BaseAdapter):
    """Direct AI API provider adapter (opaque base URL + API key)."""

    def __init__(
        self,
        api_key: Optional[str],
        base_url: Optional[str],
        registry=None,
        max_retries: int = 2,
        request_timeout_s: float = 30.0,
    ) -> None:
        super().__init__(
            provider="direct",
            registry=registry,
            max_retries=max_retries,
            request_timeout_s=request_timeout_s,
        )
        self.api_key = api_key
        self.base_url = (base_url or "").rstrip("/") or None

    def _chat(self, request: ChatRequest) -> ChatResponse:
        if not self.base_url:
            raise ProviderUnavailableError("Direct provider base URL is not configured.")
        raise ProviderUnavailableError(
            "Direct provider live HTTP client is not configured. Register an HTTP client "
            "through the service layer to enable live direct provider calls."
        )


class OllamaAdapter(BaseAdapter):
    """Local Ollama provider adapter (runs entirely on localhost, no external API)."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        registry=None,
        max_retries: int = 2,
        request_timeout_s: float = 30.0,
    ) -> None:
        super().__init__(
            provider="ollama",
            registry=registry,
            max_retries=max_retries,
            request_timeout_s=request_timeout_s,
        )
        self.base_url = base_url.rstrip("/")

    def _chat(self, request: ChatRequest) -> ChatResponse:
        # Local Ollama is reachable only when the Ollama service is running.
        # This adapter is constructed/tested without a live Ollama instance.
        raise ProviderUnavailableError(
            "Ollama live HTTP client is not configured. Register an HTTP client "
            "through the service layer to enable live Ollama calls."
        )


# ---------------------------------------------------------------------------
# Text / Vision model adapter wrappers (modality-aware routing)
# ---------------------------------------------------------------------------


class TextModelAdapter:
    """Text-capable model adapter that delegates to a provider adapter."""

    def __init__(
        self,
        provider_adapter: BaseAdapter,
        default_model: Optional[str] = None,
    ) -> None:
        self.provider_adapter = provider_adapter
        self.default_model = default_model

    def chat(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        json_mode: bool = False,
    ) -> ChatResponse:
        model_id = model or self.default_model
        if not model_id:
            raise ModelNotAvailableError("No text model specified and no default text model configured.")
        request = ChatRequest(
            messages=messages,
            model=model_id,
            modality=ModelModality.TEXT,
            max_tokens=max_tokens,
            temperature=temperature,
            tools=tools,
            json_mode=json_mode,
        )
        return self.provider_adapter.chat(request)


class VisionModelAdapter:
    """Vision-capable model adapter that delegates to a provider adapter."""

    def __init__(
        self,
        provider_adapter: BaseAdapter,
        default_model: Optional[str] = None,
    ) -> None:
        self.provider_adapter = provider_adapter
        self.default_model = default_model

    def chat(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        json_mode: bool = False,
    ) -> ChatResponse:
        model_id = model or self.default_model
        if not model_id:
            raise ModelNotAvailableError("No vision model specified and no default vision model configured.")
        request = ChatRequest(
            messages=messages,
            model=model_id,
            modality=ModelModality.VISION,
            max_tokens=max_tokens,
            temperature=temperature,
            json_mode=json_mode,
        )
        return self.provider_adapter.chat(request)


__all__ = [
    "ProviderUnavailableError",
    "ModelNotAvailableError",
    "PaidModelError",
    "ChatRequest",
    "ChatResponse",
    "BaseAdapter",
    "OpenRouterAdapter",
    "DirectAdapter",
    "OllamaAdapter",
    "TextModelAdapter",
    "VisionModelAdapter",
]
