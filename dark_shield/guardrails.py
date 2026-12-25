"""
DARCK NEURAL CORE - Dark Shield Guardrails & Security Policies (Phase 09)
Security rules: secret masking, path traversal defense, upload validation,
rate limiting, input sanitization, localhost binding, and posture scoring.
"""

from __future__ import annotations

import os
import re
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Pattern, Set, Tuple

from .models import GuardrailPolicy

_REDACTED = "***REDACTED***"

# Environment variables that commonly hold live API credentials.
_SECRET_ENV_VARS = (
    "DNC_API_KEY",
    "DNC_SECRET_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
)

_SECRET_PATTERNS: List[Tuple[Pattern, Any]] = [
    # key=value style assignments (api_key=..., password: ...)
    (
        re.compile(
            r"(?i)\b(api[_-]?key|secret|token|password|passwd|pwd|bearer|auth[_-]?key)\s*([:=])\s*"
            r"['\"]?([A-Za-z0-9_\-.+/=]{8,})['\"]?"
        ),
        lambda m: f"{m.group(1)}{m.group(2)} {_REDACTED}",
    ),
    # OpenAI-style project keys
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"), lambda _m: _REDACTED),
    # Bearer authorization headers
    (
        re.compile(r"(?i)\bbearer\s+([A-Za-z0-9_\-.+/=]{10,})"),
        lambda _m: f"Bearer {_REDACTED}",
    ),
    # AWS access key ids
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), lambda _m: _REDACTED),
]

# Dict field names whose values are always masked regardless of content.
_SENSITIVE_FIELD_NAMES: Set[str] = {
    "api_key", "apikey", "api-key", "secret", "secret_key", "password", "passwd",
    "token", "access_token", "refresh_token", "id_token", "authorization",
    "bearer", "private_key", "client_secret", "dnc_api_key", "credential", "credentials",
}


def _scrub_string(value: str, secrets: Set[str]) -> str:
    result = value
    # Longest secrets first so overlapping credentials are fully removed.
    for secret in sorted(secrets, key=len, reverse=True):
        if secret in result:
            result = result.replace(secret, _REDACTED)
    for pattern, repl in _SECRET_PATTERNS:
        result = pattern.sub(repl, result)
    return result


def _mask_value(data: Any, secrets: Set[str]) -> Any:
    if isinstance(data, str):
        return _scrub_string(data, secrets) if data else data
    if isinstance(data, dict):
        cleaned: Dict[Any, Any] = {}
        for key, val in data.items():
            if str(key).lower() in _SENSITIVE_FIELD_NAMES:
                cleaned[key] = _REDACTED
            else:
                cleaned[key] = _mask_value(val, secrets)
        return cleaned
    if isinstance(data, list):
        return [_mask_value(item, secrets) for item in data]
    if isinstance(data, tuple):
        return tuple(_mask_value(item, secrets) for item in data)
    if isinstance(data, set):
        return {_mask_value(item, secrets) for item in data}
    return data


def mask_secrets(data: Any, extra_secrets: Optional[List[str]] = None) -> Any:
    """
    Recursively scrub sensitive secrets, API keys, and Bearer tokens from
    strings, dicts, lists, and tuples before they reach logs or UI responses.
    Live credentials from the process environment are masked automatically.
    """
    secrets_to_mask: Set[str] = set()
    for raw in extra_secrets or []:
        if isinstance(raw, str) and len(raw.strip()) >= 6:
            secrets_to_mask.add(raw.strip())
    for env_key in _SECRET_ENV_VARS:
        env_val = os.environ.get(env_key)
        if env_val and len(env_val.strip()) >= 6:
            secrets_to_mask.add(env_val.strip())
    return _mask_value(data, secrets_to_mask)


# -- Path traversal defense ----------------------------------------------


def validate_safe_path(base_dir: Path | str, target_rel_path: str) -> Path:
    """
    Prevent Path Traversal vulnerabilities (e.g. `../../etc/passwd`, absolute
    escapes, or null bytes). Raises ValueError unless the resolved target
    stays inside `base_dir`.
    """
    raw = str(target_rel_path or "").strip()
    if not raw:
        raise ValueError("Target path must be provided.")
    if "\x00" in raw:
        raise ValueError("Null byte detected in path.")

    base = Path(base_dir).resolve()
    candidate = (base / raw).resolve()
    try:
        candidate.relative_to(base)
    except ValueError as exc:
        raise ValueError(
            f"Path Traversal detected: '{target_rel_path}' escapes root directory."
        ) from exc
    return candidate


# -- Upload validation ----------------------------------------------------


def validate_file_upload(
    filename: str,
    file_size_bytes: int,
    allowed_exts: List[str],
    blocked_exts: List[str],
    max_bytes: int,
) -> bool:
    """Validate upload filename, extension, and size against security policy."""
    raw = str(filename or "").strip()
    if not raw:
        raise ValueError("Filename is required for upload.")
    if "\x00" in raw or "/" in raw or "\\" in raw or ".." in raw:
        raise ValueError(f"Invalid upload filename '{filename}': potential path traversal.")

    ext = Path(raw).suffix.lower()
    blocked_set = {e.lower() for e in blocked_exts}
    if ext in blocked_set:
        raise ValueError(f"File extension '{ext}' is forbidden by Dark Shield upload policy.")

    allowed_set = {e.lower() for e in allowed_exts}
    if allowed_set and ext not in allowed_set:
        raise ValueError(f"File extension '{ext}' is not in the allowed upload list.")

    if file_size_bytes > max_bytes:
        raise ValueError(f"File size ({file_size_bytes} bytes) exceeds max limit ({max_bytes} bytes).")
    return True


# -- Untrusted input sanitization -----------------------------------------


def sanitize_untrusted_text(text: str, max_len: int = 100000) -> str:
    """
    Treat external web content, uploaded files, and external AI outputs as
    UNTRUSTED. Removes raw script tags, javascript: URIs, and control chars.
    """
    if not text or not isinstance(text, str):
        return ""
    truncated = text[:max_len]
    clean = re.sub(r"<script.*?>.*?</script>", "[REMOVED_SCRIPT]", truncated, flags=re.IGNORECASE | re.DOTALL)
    clean = re.sub(r"javascript:", "no_javascript:", clean, flags=re.IGNORECASE)
    clean = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]", "", clean)
    return clean


# -- Rate limiting ---------------------------------------------------------


class RateLimiter:
    """Thread-safe sliding-window rate limiter."""

    def __init__(self, window_s: float = 60.0) -> None:
        self.window_s = window_s
        self._history: Dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def is_allowed(self, client_key: str, max_requests: int) -> Tuple[bool, int]:
        now = time.monotonic()
        with self._lock:
            q = self._history[client_key]
            cutoff = now - self.window_s
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= max_requests:
                return False, len(q)
            q.append(now)
            return True, len(q)

    def reset(self, client_key: Optional[str] = None) -> None:
        with self._lock:
            if client_key:
                self._history.pop(client_key, None)
            else:
                self._history.clear()


# -- Binding & posture helpers ----------------------------------------------


def check_localhost_binding(host: str) -> bool:
    """Verify a server binding host is loopback-only (never exposed remotely)."""
    raw = str(host or "").strip().lower()
    if not raw:
        return False
    if raw.startswith("["):
        host_part = raw.split("]", 1)[0].lstrip("[")
    elif raw.count(":") == 1:
        host_part = raw.rsplit(":", 1)[0]
    else:
        host_part = raw
    return host_part in ("127.0.0.1", "localhost", "::1")


def default_guardrail_policies() -> List[GuardrailPolicy]:
    """Return the default set of Dark Shield guardrail policy objects."""
    return [
        GuardrailPolicy(
            policy_id="api_auth",
            title="API Authentication & Token Validation",
            description="Enforces API key / Bearer token authorization on remote request endpoints.",
            enabled=False,  # Opt-in; driven by config.api_auth_enabled
            severity="high",
            category="authentication",
            weight=20,
        ),
        GuardrailPolicy(
            policy_id="rate_limiting",
            title="Request Rate Limiting",
            description="Protects endpoints against brute-force and denial-of-service attacks.",
            enabled=True,
            severity="medium",
            category="access_control",
            weight=15,
        ),
        GuardrailPolicy(
            policy_id="path_traversal",
            title="Path Traversal Protection",
            description="Blocks parent directory escape and null-byte path manipulation attempts.",
            enabled=True,
            severity="high",
            category="input_protection",
            weight=20,
        ),
        GuardrailPolicy(
            policy_id="upload_validation",
            title="File Upload Security Filter",
            description="Enforces strict file extension whitelist and size limits on uploads.",
            enabled=True,
            severity="high",
            category="input_protection",
            weight=15,
        ),
        GuardrailPolicy(
            policy_id="secret_masking",
            title="Secret & Key Masking Engine",
            description="Scrubs API keys, secrets, and credentials from all logs, UI responses and errors.",
            enabled=True,
            severity="high",
            category="system_defense",
            weight=15,
        ),
        GuardrailPolicy(
            policy_id="localhost_binding",
            title="Localhost-Only Default Binding",
            description="Ensures the system server binds exclusively to 127.0.0.1 by default.",
            enabled=True,
            severity="medium",
            category="access_control",
            weight=15,
        ),
    ]


def calculate_posture_score(
    policies: Dict[str, GuardrailPolicy],
    failed_auth_count: int = 0,
    rate_limit_hits: int = 0,
) -> Dict[str, Any]:
    """Calculate the real system posture score from active guardrails and incident telemetry."""
    if not policies:
        return {"score_percent": 100, "status": "OPTIMAL", "active_policies": 0, "total_policies": 0}

    total_weight = sum(p.weight for p in policies.values())
    active_weight = sum(p.weight for p in policies.values() if p.enabled)
    base_score = (active_weight / total_weight * 100) if total_weight > 0 else 100.0

    # Penalize recent security incidents slightly (capped).
    penalty = min(25.0, (failed_auth_count * 2.0) + (rate_limit_hits * 1.0))
    final_score = max(0, min(100, int(round(base_score - penalty))))

    if final_score >= 85:
        status = "OPTIMAL"
    elif final_score >= 65:
        status = "PROTECTED"
    elif final_score >= 45:
        status = "DEGRADED"
    else:
        status = "VULNERABLE"

    return {
        "score_percent": final_score,
        "status": status,
        "active_policies": sum(1 for p in policies.values() if p.enabled),
        "total_policies": len(policies),
        "penalty_applied": penalty,
    }