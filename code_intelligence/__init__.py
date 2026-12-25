"""
DARCK NEURAL CORE — Code Intelligence (Phase 08)
Safe programming analysis, documentation/test suggestions, backup-first approval-gated
changes with rollback, restricted execution, and DARK EVOLUTION integration.
"""

from .analyzers import analyze_content, detect_language, sha256_text
from .models import (
    ChangeProposal,
    ChangeReport,
    CodeIntelligenceConfig,
    CodeIssue,
    FileAnalysis,
    SUPPORTED_LANGUAGES,
    load_code_config,
    save_code_config,
)
from .module import CodeIntelligenceModule
from .service import CodeIntelligenceService
from .storage import CodeIntelligenceStorage

__all__ = [
    "ChangeProposal",
    "ChangeReport",
    "CodeIntelligenceConfig",
    "CodeIntelligenceModule",
    "CodeIntelligenceService",
    "CodeIntelligenceStorage",
    "CodeIssue",
    "FileAnalysis",
    "SUPPORTED_LANGUAGES",
    "analyze_content",
    "detect_language",
    "load_code_config",
    "save_code_config",
    "sha256_text",
]
