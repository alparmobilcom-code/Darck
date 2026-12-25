"""DARCK NEURAL CORE — Persistent Knowledge Vault Package (Phase 05)."""

from .migrations import LATEST_SCHEMA_VERSION, MIGRATIONS, MigrationManager
from .models import (
    CONFIRMED_CONFIDENCE_THRESHOLD,
    DEFAULT_CONFIDENCE,
    DEFAULT_CATEGORIES,
    KnowledgeHistoryEntry,
    KnowledgeItem,
    KnowledgeRelationship,
    OriginType,
    Provenance,
    RelationType,
    SourceReference,
    VaultConfig,
    VerificationStatus,
    compute_content_hash,
    is_confirmed_fact,
    load_vault_config,
    verification_warning,
)
from .module import KnowledgeVaultModule
from .service import KnowledgeVaultService, UnverifiedKnowledgeError
from .store import DuplicateKnowledgeError, KnowledgeVaultStore

__all__ = [
    "CONFIRMED_CONFIDENCE_THRESHOLD",
    "DEFAULT_CONFIDENCE",
    "DEFAULT_CATEGORIES",
    "DuplicateKnowledgeError",
    "KnowledgeHistoryEntry",
    "KnowledgeItem",
    "KnowledgeRelationship",
    "KnowledgeVaultModule",
    "KnowledgeVaultService",
    "KnowledgeVaultStore",
    "LATEST_SCHEMA_VERSION",
    "MIGRATIONS",
    "MigrationManager",
    "OriginType",
    "Provenance",
    "RelationType",
    "SourceReference",
    "UnverifiedKnowledgeError",
    "VaultConfig",
    "VerificationStatus",
    "compute_content_hash",
    "is_confirmed_fact",
    "load_vault_config",
    "verification_warning",
]
