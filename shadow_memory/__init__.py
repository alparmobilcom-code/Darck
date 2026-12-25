"""DARCK NEURAL CORE — Persistent Shadow Memory Package (Phase 06)."""

from .migrations import LATEST_SCHEMA_VERSION, MIGRATIONS, MigrationManager
from .models import (
    Approval,
    MemoryConfig,
    MemoryHistoryEntry,
    MemoryItem,
    MemoryRelationship,
    PrivacyScreening,
    importance_label,
    load_memory_config,
)
from .module import ShadowMemoryModule
from .privacy import (
    SecretDetectedError,
    SensitivePiIDetectedError,
    redact_text,
    screen_fields,
    screen_text,
)
from .service import ShadowMemoryService
from .store import DuplicateMemoryError, ShadowMemoryStore

__all__ = [
    "Approval",
    "DuplicateMemoryError",
    "LATEST_SCHEMA_VERSION",
    "MIGRATIONS",
    "MemoryConfig",
    "MemoryHistoryEntry",
    "MemoryItem",
    "MemoryRelationship",
    "MigrationManager",
    "PrivacyScreening",
    "SecretDetectedError",
    "SensitivePiIDetectedError",
    "ShadowMemoryModule",
    "ShadowMemoryService",
    "ShadowMemoryStore",
    "importance_label",
    "load_memory_config",
    "redact_text",
    "screen_fields",
    "screen_text",
]
