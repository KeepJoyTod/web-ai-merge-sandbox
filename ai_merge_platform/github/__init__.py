"""Fail-closed, local-only GitHub event adaptation for AI Merge Shadow mode."""

from .shadow import (
    PullRequestEvent,
    ShadowHandoffDecision,
    evaluate_shadow_handoff,
)
from .candidate_writer import (
    CandidateWritePlan,
    CandidateWriteRequest,
    plan_candidate_write,
)

__all__ = [
    "PullRequestEvent",
    "ShadowHandoffDecision",
    "evaluate_shadow_handoff",
    "CandidateWritePlan",
    "CandidateWriteRequest",
    "plan_candidate_write",
]
