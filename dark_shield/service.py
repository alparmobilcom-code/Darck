"""
DARCK NEURAL CORE - Dark Shield Security Service (Phase 09)
Central security coordinator: API auth, permission checks, rate limiting,
path traversal, upload validation, secret masking, database backup
protection, posture verification, and audit logging.
"""

from __future__ import annotations

import hmac
import os
import shutil
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.event_bus import EventBus
from core.logging_system import StructuredLogger

from .guardrails import (
    RateLimiter,
    calculate_posture_score,
    check_localhost_binding,
    default_guardrail_policies,
    mask_secrets,
    sanitize_untrusted_text,
    validate_file_upload,
    validate_safe_path,
)
from .models import (
    DarkShieldConfig,
    GuardrailPolicy,
    ROLE_PERMISSIONS,
    SecurityAuditEvent,
    load_shield_config,
    utc_now_iso,
)
from .storage import DarkShieldStorage


class DarkShieldService:
    """Security management service enforcing Dark Shield guardrails."""

    def __init__(
        self,
        config: Optional[DarkShieldConfig] = None,
        storage: Optional[DarkShieldStorage] = None,
        event_bus: Optional[EventBus] = None,
        logger: Optional[StructuredLogger] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.config = config or load_shield_config()
        self.config.validate()
        self.base_dir = Path(self.config.base_dir).resolve()
        self.storage = storage if storage is not None else DarkShieldStorage(self.config.resolved_db_path())
        self._owns_storage = storage is None
        self.event_bus = event_bus
        self.logger = logger
        self.rate_limiter = RateLimiter(window_s=60.0)
        self._init_default_policies()

    def close(self) -> None:
        if self._owns_storage:
            self.storage.close()

    # -- Plumbing ---------------------------------------------------------

    def _log(self, level: str, message: str, error: Optional[BaseException] = None, **ctx: Any) -> None:
        if self.logger is not None:
            self.logger.log(level, "dark_shield", message, context=ctx, error=error)

    def _emit(self, topic: str, payload: Dict[str, Any]) -> None:
        if self.event_bus is not None:
            self.event_bus.publish(topic, payload, source="dark_shield")

    # -- Audit logging ------------------------------------------------------

    def log_security_event(
        self,
        event_type: str,
        severity: str,
        summary: str,
        details: Optional[Dict[str, Any]] = None,
        actor: str = "system",
        client_ip: str = "127.0.0.1",
    ) -> SecurityAuditEvent:
        """Create and persist an immutable, secret-masked security audit event."""
        masked_details = mask_secrets(details or {})
        masked_summary = str(mask_secrets(summary or ""))
        evt = SecurityAuditEvent(
            event_type=str(event_type or "unknown"),
            severity=str(severity or "info").lower(),
            summary=masked_summary,
            details=masked_details if isinstance(masked_details, dict) else {},
            actor=str(actor or "system"),
            client_ip=str(client_ip or "127.0.0.1"),
        )
        saved = self.storage.log_event(evt)
        self._emit(
            f"dark_shield.{saved.event_type}",
            {"event_id": saved.event_id, "severity": saved.severity, "summary": masked_summary},
        )
        if saved.severity in ("high", "medium"):
            level = "WARNING" if saved.severity == "medium" else "ERROR"
            self._log(level, f"Security Alert [{saved.severity.upper()}]: {masked_summary}")
        return saved

    def list_audit_logs(
        self,
        severity: Optional[str] = None,
        event_type: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        return [
            e.to_dict()
            for e in self.storage.list_logs(
                severity=severity, event_type=event_type, search=search, limit=limit, offset=offset
            )
        ]

    # -- Policy management ----------------------------------------------------

    def _init_default_policies(self) -> None:
        existing = self.storage.get_policies()
        for p in default_guardrail_policies():
            if p.policy_id in existing:
                continue
            if p.policy_id == "api_auth":
                p.enabled = self.config.api_auth_enabled
            elif p.policy_id == "rate_limiting":
                p.enabled = self.config.rate_limit_enabled
            elif p.policy_id == "path_traversal":
                p.enabled = self.config.path_traversal_protection
            elif p.policy_id == "upload_validation":
                p.enabled = self.config.upload_validation_enabled
            elif p.policy_id == "secret_masking":
                p.enabled = self.config.secret_masking_enabled
            elif p.policy_id == "localhost_binding":
                p.enabled = self.config.localhost_only_binding
            self.storage.upsert_policy(p)

    def get_policies(self) -> Dict[str, GuardrailPolicy]:
        return self.storage.get_policies()

    def get_policy(self, policy_id: str) -> Optional[GuardrailPolicy]:
        return self.storage.get_policy(policy_id)

    def set_policy_state(self, policy_id: str, enabled: bool, actor: str = "operator") -> Dict[str, Any]:
        """Enable/disable a guardrail policy and record the change in the audit log."""
        with self._lock:
            policies = self.get_policies()
            if policy_id not in policies:
                raise ValueError(f"Unknown security policy '{policy_id}'.")
            updated = self.storage.set_policy_enabled(policy_id, bool(enabled))
        if updated:
            self.log_security_event(
                event_type="policy_toggled",
                severity="low",
                summary=f"Security policy '{policy_id}' set to {'ENABLED' if enabled else 'DISABLED'}",
                details={"policy_id": policy_id, "enabled": bool(enabled)},
                actor=actor,
            )
        return {"ok": updated, "policy_id": policy_id, "enabled": bool(enabled)}

    # -- API authentication & authorization -----------------------------------

    def validate_api_auth(
        self,
        provided_key: Optional[str],
        required_permission: str = "read",
        client_ip: str = "127.0.0.1",
    ) -> Dict[str, Any]:
        """Validate API key authentication and verify permissions if auth policy is enabled."""
        policies = self.get_policies()
        auth_policy = policies.get("api_auth")
        if not auth_policy or not auth_policy.enabled:
            return {"authenticated": True, "role": self.config.default_role, "enforced": False}

        env_key = os.environ.get("DNC_API_KEY", "").strip()
        key_to_check = str(provided_key or "").strip()
        if not key_to_check:
            self.log_security_event(
                event_type="auth_failure",
                severity="high",
                summary="Missing API key in request",
                client_ip=client_ip,
            )
            return {"authenticated": False, "error": "API key required.", "status_code": 401}

        # Constant-time comparison prevents timing side-channel key leaks.
        is_valid = bool(env_key and hmac.compare_digest(key_to_check, env_key))
        if not is_valid:
            self.log_security_event(
                event_type="auth_failure",
                severity="high",
                summary="Invalid API key provided",
                details={"provided_key_length": len(key_to_check)},
                client_ip=client_ip,
            )
            return {"authenticated": False, "error": "Invalid API key.", "status_code": 403}

        role = "admin"
        perms = ROLE_PERMISSIONS.get(role, set())
        if required_permission and required_permission not in perms:
            self.log_security_event(
                event_type="permission_denied",
                severity="medium",
                summary=f"Role '{role}' lacks permission '{required_permission}'",
                client_ip=client_ip,
            )
            return {
                "authenticated": False,
                "error": f"Permission '{required_permission}' denied.",
                "status_code": 403,
            }
        return {"authenticated": True, "role": role, "enforced": True}

    # -- Rate limiting -----------------------------------------------------------

    def check_rate_limit(self, client_ip: str = "127.0.0.1") -> Dict[str, Any]:
        """Check request rate limits for a client IP."""
        policies = self.get_policies()
        rl_policy = policies.get("rate_limiting")
        if not rl_policy or not rl_policy.enabled:
            return {"allowed": True, "enforced": False}

        allowed, count = self.rate_limiter.is_allowed(client_ip, self.config.max_requests_per_minute)
        if not allowed:
            self.log_security_event(
                event_type="rate_limit_exceeded",
                severity="medium",
                summary=f"Rate limit exceeded for IP {client_ip} ({count} requests/min)",
                details={"request_count": count, "max_allowed": self.config.max_requests_per_minute},
                client_ip=client_ip,
            )
            return {"allowed": False, "error": "Rate limit exceeded. Please wait.", "status_code": 429}
        return {"allowed": True, "enforced": True, "current_count": count}

    # -- Path & upload validation -----------------------------------------------

    def validate_path(self, rel_path: str, client_ip: str = "127.0.0.1") -> Path:
        """Validate a relative path against path traversal attacks (if enforced)."""
        policies = self.get_policies()
        pt_policy = policies.get("path_traversal")
        if pt_policy and pt_policy.enabled:
            try:
                return validate_safe_path(self.base_dir, rel_path)
            except ValueError as exc:
                self.log_security_event(
                    event_type="path_traversal_attempt",
                    severity="high",
                    summary=f"Path Traversal attempt blocked: '{rel_path}'",
                    details={"error": str(exc)},
                    client_ip=client_ip,
                )
                raise
        return (self.base_dir / rel_path).resolve()

    def validate_upload(self, filename: str, file_size_bytes: int, client_ip: str = "127.0.0.1") -> bool:
        """Validate a file upload against the configured upload security policy."""
        policies = self.get_policies()
        up_policy = policies.get("upload_validation")
        if up_policy and up_policy.enabled:
            try:
                validate_file_upload(
                    filename=filename,
                    file_size_bytes=file_size_bytes,
                    allowed_exts=self.config.allowed_upload_extensions,
                    blocked_exts=self.config.blocked_upload_extensions,
                    max_bytes=self.config.max_upload_size_bytes,
                )
            except ValueError as exc:
                self.log_security_event(
                    event_type="upload_validation_failed",
                    severity="medium",
                    summary=f"Forbidden file upload blocked: '{filename}'",
                    details={"error": str(exc), "size": file_size_bytes},
                    client_ip=client_ip,
                )
                raise
        return True

    def sanitize_text(self, text: str, max_len: int = 100000) -> str:
        """Sanitize untrusted external text (web content, uploads, AI output)."""
        return sanitize_untrusted_text(text, max_len=max_len)

    def mask_payload(self, data: Any, extra_secrets: Optional[List[str]] = None) -> Any:
        """Public masking entry point used by logs, UI responses, and error handlers."""
        return mask_secrets(data, extra_secrets=extra_secrets)

    # -- Backup protection (WAL safe) ---------------------------------------------

    def backup_database(self, db_file_path: Path | str, actor: str = "system") -> Path:
        """
        Create a timestamped database backup. Uses the SQLite online backup API
        first so WAL contents are included; falls back to a plain file copy for
        non-SQLite files.
        """
        src = Path(db_file_path).resolve()
        if not src.exists():
            raise FileNotFoundError(f"Database file '{src}' does not exist for backup.")
        backup_dir = self.config.resolved_backup_dir()
        backup_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dest = backup_dir / f"{src.stem}.{ts}.bak"

        backed_up = False
        try:
            src_conn = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True, timeout=10.0)
            try:
                dst_conn = sqlite3.connect(str(dest))
                try:
                    with dst_conn:
                        src_conn.backup(dst_conn)
                finally:
                    dst_conn.close()
            finally:
                src_conn.close()
            backed_up = True
        except sqlite3.Error:
            backed_up = False
        if not backed_up:
            shutil.copy2(src, dest)

        self.log_security_event(
            event_type="database_backup",
            severity="low",
            summary=f"Created secure database backup for {src.name}",
            details={"source": str(src), "backup_path": str(dest)},
            actor=actor,
        )
        return dest

    def verify_backup_integrity(self, backup_path: Path | str) -> Dict[str, Any]:
        """Run SQLite integrity_check against a backup file."""
        target = Path(backup_path).resolve()
        if not target.exists():
            return {"ok": False, "result": "missing file"}
        try:
            conn = sqlite3.connect(f"file:{target.as_posix()}?mode=ro", uri=True, timeout=10.0)
            try:
                row = conn.execute("PRAGMA integrity_check;").fetchone()
                result = str(row[0]) if row else "unknown"
            finally:
                conn.close()
            return {"ok": result == "ok", "result": result}
        except sqlite3.Error as exc:
            return {"ok": False, "result": f"not a sqlite database ({exc})"}

    # -- Reporting ------------------------------------------------------------------

    def security_report(self) -> Dict[str, Any]:
        """Return comprehensive Dark Shield posture, statistics, policies and audit logs."""
        policies = self.get_policies()
        stats = self.storage.stats()
        posture = calculate_posture_score(
            policies,
            failed_auth_count=stats["high_severity_events"],
            rate_limit_hits=stats["medium_severity_events"],
        )
        return {
            "ok": True,
            "phase": "09",
            "posture": posture,
            "stats": stats,
            "policies": [p.to_dict() for p in policies.values()],
            "recent_audit_logs": [log.to_dict() for log in self.storage.list_logs(limit=30)],
            "config": self.config.to_public_dict(),
            "wal_mode": self.storage.wal_enabled(),
        }

    def status(self) -> Dict[str, Any]:
        policies = self.get_policies()
        posture = calculate_posture_score(policies)
        return {
            "ok": True,
            "phase": "09",
            "posture_score": posture["score_percent"],
            "posture_status": posture["status"],
            "active_policies": posture["active_policies"],
            "total_policies": posture["total_policies"],
            "stats": self.storage.stats(),
        }