"""
DARCK NEURAL CORE — Shadow Memory Privacy & Secret Screening (Phase 06)
Hard policy:
  * Passwords, API keys, access tokens and other secrets are NEVER stored.
  * Sensitive personal information is NEVER stored silently; it requires an
    explicit user acknowledgment and is visibly labeled in retrieval/export.
Detection results never include the matched secret/PII value itself.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Tuple

SECRET_CATEGORIES: Tuple[str, ...] = (
    "password",
    "api_key",
    "access_token",
    "private_key",
    "credential_uri",
    "secret_assignment",
)

PII_CATEGORIES: Tuple[str, ...] = (
    "email_address",
    "phone_number",
    "national_id",
    "payment_card",
    "bank_account",
    "street_address",
    "date_of_birth",
    "passport_number",
)

# High-signal secret patterns (never echo matched text in errors or logs).
_SECRET_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("private_key", re.compile(r"-----BEGIN\s+[A-Z0-9 ]*PRIVATE KEY-----", re.I)),
    ("api_key", re.compile(r"\b(?:sk|pk_live|rk_live)-[A-Za-z0-9_\-]{16,}\b")),
    ("api_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}\b")),
    ("access_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("access_token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("access_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b")),
    ("access_token", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b")),
    ("access_token", re.compile(r"\bBearer\s+[A-Za-z0-9._\-+/=]{12,}\b", re.I)),
    (
        "credential_uri",
        re.compile(r"\b[a-z][a-z0-9+.\-]*://[^\s:/@]+:[^\s/@]+@", re.I),
    ),
    (
        "password",
        re.compile(
            r"\b(?:password|passwd|pwd|passphrase)\s*[:=]\s*(?!\s*(?:<|\{|\$|None|null|undefined|REDACTED|OMITTED))[^\s,;]{3,}",
            re.I,
        ),
    ),
    (
        "api_key",
        re.compile(
            r"\b(?:api[_\- ]?key|client[_\- ]?secret|secret[_\- ]?key|access[_\- ]?key[_\- ]?id|auth[_\- ]?token|refresh[_\- ]?token|session[_\- ]?token|private[_\- ]?token)\s*[:=]\s*(?!\s*(?:<|\{|\$|None|null|undefined|REDACTED|OMITTED))[^\s,;]{6,}",
            re.I,
        ),
    ),
    (
        "access_token",
        re.compile(
            r"\b(?:access[_\- ]?token|bearer[_\- ]?token|oauth[_\- ]?token|token)\s*[:=]\s*(?!\s*(?:<|\{|\$|None|null|undefined|REDACTED|OMITTED))[^\s,;]{8,}",
            re.I,
        ),
    ),
    (
        "secret_assignment",
        re.compile(
            r"\b(?:secret|credentials?|private[_\- ]?key)\s*[:=]\s*(?!\s*(?:<|\{|\$|None|null|undefined|REDACTED|OMITTED))[^\s,;]{6,}",
            re.I,
        ),
    ),
]

_PII_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("email_address", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    ("national_id", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("phone_number", re.compile(r"(?<!\w)(?:\+\d{1,3}[\s.\-]?)?(?:\(\d{2,4}\)[\s.\-]?|\d{2,4}[\s.\-])\d{3,4}[\s.\-]?\d{3,4}(?!\w)")),
    ("bank_account", re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")),
    (
        "date_of_birth",
        re.compile(r"\b(?:date of birth|dob|born on)\s*[:=]?\s*\d{1,4}[/\-.]\d{1,2}[/\-.]\d{2,4}\b", re.I),
    ),
    (
        "passport_number",
        re.compile(r"\b(?:passport(?: no\.?| number| #)?)\s*[:=]?\s*[A-Z0-9]{6,12}\b", re.I),
    ),
    (
        "street_address",
        re.compile(
            r"\b\d{1,5}\s+[A-Z][a-zA-Z.\-]+\s+(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Boulevard|Blvd\.?|Lane|Ln\.?|Drive|Dr\.?)\b"
        ),
    ),
]

_CARD_CANDIDATE = re.compile(r"(?<!\d)(?:\d[\s\-]?){12,18}\d(?!\d)")


def _luhn_valid(digits: str) -> bool:
    if not 13 <= len(digits) <= 19 or not digits.isdigit():
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


@dataclass(frozen=True)
class ScreeningResult:
    secrets: Tuple[str, ...] = ()
    pii: Tuple[str, ...] = ()
    fields: Tuple[str, ...] = ()
    safe: bool = True

    @property
    def has_secrets(self) -> bool:
        return bool(self.secrets)

    @property
    def has_pii(self) -> bool:
        return bool(self.pii)

    def summary(self) -> str:
        if self.has_secrets:
            return "Blocked: secret-like content detected (" + ", ".join(sorted(set(self.secrets))) + ")."
        if self.has_pii:
            return "Sensitive personal information detected (" + ", ".join(sorted(set(self.pii))) + ")."
        return "No secrets or sensitive PII detected."

    def to_dict(self) -> Dict[str, object]:
        return {
            "safe": self.safe,
            "has_secrets": self.has_secrets,
            "has_pii": self.has_pii,
            "secret_categories": sorted(set(self.secrets)),
            "pii_categories": sorted(set(self.pii)),
            "fields": sorted(set(self.fields)),
            "policy": "Secrets are never stored; sensitive PII requires explicit user acknowledgment.",
        }


def screen_text(text: str) -> Tuple[List[str], List[str]]:
    """Return (secret_categories, pii_categories) without exposing matched values."""
    if not text:
        return [], []
    secrets: List[str] = []
    pii: List[str] = []
    for category, pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            secrets.append(category)
    for category, pattern in _PII_PATTERNS:
        if pattern.search(text):
            pii.append(category)
    for match in _CARD_CANDIDATE.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if _luhn_valid(digits):
            pii.append("payment_card")
            break
    return sorted(set(secrets)), sorted(set(pii))


def screen_fields(fields: Dict[str, object]) -> ScreeningResult:
    """Screen every user-supplied text field of a memory record."""
    secrets: List[str] = []
    pii: List[str] = []
    flagged_fields: List[str] = []
    for name, value in fields.items():
        if not isinstance(value, str) or not value.strip():
            continue
        s, p = screen_text(value)
        if s or p:
            flagged_fields.append(name)
            secrets.extend(s)
            pii.extend(p)
    secrets_sorted = sorted(set(secrets))
    pii_sorted = sorted(set(pii))
    return ScreeningResult(
        secrets=tuple(secrets_sorted),
        pii=tuple(pii_sorted),
        fields=tuple(flagged_fields),
        safe=not secrets_sorted and not pii_sorted,
    )


def redact_text(text: str) -> str:
    """Optional helper for callers who want to sanitize before requesting approval."""
    if not text:
        return ""
    out = text
    for _category, pattern in _SECRET_PATTERNS:
        out = pattern.sub("[REDACTED-SECRET]", out)
    for _category, pattern in _PII_PATTERNS:
        out = pattern.sub("[REDACTED-PII]", out)
    out = _CARD_CANDIDATE.sub(
        lambda m: "[REDACTED-PII]" if _luhn_valid(re.sub(r"\D", "", m.group(0))) else m.group(0),
        out,
    )
    return out


@dataclass
class PrivacyDecision:
    result: ScreeningResult
    allow_sensitive_pii: bool = False
    pii_acknowledgment_note: str = ""
    notes: List[str] = field(default_factory=list)

    def enforce(self) -> Dict[str, object]:
        """Raise on secrets or unacknowledged PII; return audit metadata otherwise."""
        if self.result.has_secrets:
            raise SecretDetectedError(self.result)
        if self.result.has_pii:
            ack = (self.pii_acknowledgment_note or "").strip().lower()
            has_ack_word = any(w in ack for w in ("consent", "approve", "allow", "acknowledge", "ok", "yes"))
            if not (self.allow_sensitive_pii and has_ack_word):
                raise SensitivePiIDetectedError(self.result)
            self.notes.append("Sensitive PII stored with explicit user acknowledgment.")
        return {
            "secrets_detected": self.result.has_secrets,
            "sensitive_pii_detected": self.result.has_pii,
            "pii_explicitly_allowed": self.result.has_pii,
            "screening_note": "; ".join(
                self.notes + ([self.result.summary()] if self.result.has_pii else [])
            )[:500],
        }


class SecretDetectedError(ValueError):
    """Raised whenever secret-like content is detected; never includes raw values."""

    def __init__(self, result: ScreeningResult) -> None:
        self.result = result
        super().__init__(
            "Refusing to store memory: "
            + result.summary()
            + " Passwords, API keys, tokens and secrets are never stored."
        )


class SensitivePiIDetectedError(ValueError):
    """Raised when sensitive PII is submitted without explicit user acknowledgment."""

    def __init__(self, result: ScreeningResult) -> None:
        self.result = result
        super().__init__(
            "Refusing to silently store sensitive personal information: "
            + result.summary()
            + " Set allow_sensitive_pii=True and provide an explicit pii_acknowledgment_note to store it."
        )
