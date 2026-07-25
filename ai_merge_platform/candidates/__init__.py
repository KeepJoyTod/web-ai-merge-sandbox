"""Deterministic candidate sources used before any AI fallback."""

from .git_baseline import (
    GitBaselineError,
    GitBaselineRequest,
    GitBaselineResult,
    GitConflictRecord,
    generate_git_baseline,
)
from .contracts import CandidateAttempt, CandidateSelection, CandidateSelectionRequest
from .service import CandidateSelectionError, select_candidate

__all__ = [
    "GitBaselineError",
    "GitBaselineRequest",
    "GitBaselineResult",
    "GitConflictRecord",
    "generate_git_baseline",
    "CandidateAttempt",
    "CandidateSelection",
    "CandidateSelectionRequest",
    "CandidateSelectionError",
    "select_candidate",
]
