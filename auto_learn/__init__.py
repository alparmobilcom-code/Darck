"""
DARCK NEURAL CORE — Auto Learn (Phase 07)
Controlled automatic learning & research scheduler for permitted public information.
Never retrains the underlying AI model.
"""

from .models import (
    DailyUsage,
    LearnedItem,
    LearningConfig,
    LearningRun,
    ResearchTopic,
    is_within_operating_hours,
    load_learning_config,
    save_learning_config,
)
from .module import AutoLearnModule
from .quality import SourceQuality, evaluate_source
from .service import AutoLearnService
from .storage import AutoLearnStorage

__all__ = [
    "AutoLearnModule",
    "AutoLearnService",
    "AutoLearnStorage",
    "DailyUsage",
    "LearnedItem",
    "LearningConfig",
    "LearningRun",
    "ResearchTopic",
    "SourceQuality",
    "evaluate_source",
    "is_within_operating_hours",
    "load_learning_config",
    "save_learning_config",
]
