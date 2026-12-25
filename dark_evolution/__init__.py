"""
DARCK NEURAL CORE — Dark Evolution (Phase 10)
Controlled self-improvement proposal system with mandatory approval, backup, isolated
testing, deployment and rollback gates plus a persistent development history.
"""

from .analyzers import FindingDraft, analyze_project
from .models import (
    DarkEvolutionConfig,
    EvolutionProposal,
    MANDATORY_PROTECTED_PATTERNS,
    ProtectedPathError,
    is_protected_path,
    load_evolution_config,
    save_evolution_config,
    utc_now_iso,
)
from .module import DarkEvolutionModule
from .patch_generator import (
    generate_auto_patch,
    generate_patch_test,
    generated_test_filename,
    public_symbol_names,
    unified_diff_for,
)
from .service import DarkEvolutionService
from .storage import DarkEvolutionStorage

__all__ = [
    "DarkEvolutionConfig",
    "DarkEvolutionModule",
    "DarkEvolutionService",
    "DarkEvolutionStorage",
    "EvolutionProposal",
    "FindingDraft",
    "MANDATORY_PROTECTED_PATTERNS",
    "ProtectedPathError",
    "analyze_project",
    "generate_auto_patch",
    "generate_patch_test",
    "generated_test_filename",
    "is_protected_path",
    "load_evolution_config",
    "public_symbol_names",
    "save_evolution_config",
    "unified_diff_for",
    "utc_now_iso",
]
