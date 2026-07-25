"""Contracts for the ordered, auditable candidate-source selector."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from ai_merge_platform.contracts import CandidateRecord
from ai_merge_platform.model.contracts import ProposalContext

from .git_baseline import GitBaselineRequest


CandidateSource = Literal["git", "mergiraf", "model", "abstain"]
AttemptOutcome = Literal["selected", "rejected", "unavailable", "abstained"]


@dataclass(frozen=True)
class CandidateAttempt:
    source: Literal["git", "mergiraf", "model"]
    outcome: AttemptOutcome
    reason_codes: tuple[str, ...]
    claimed_result_tree: str | None
    source_version_digest: str | None


@dataclass(frozen=True)
class CandidateSelection:
    """One selected candidate or abstention with deterministic source evidence."""

    record: CandidateRecord
    source: CandidateSource
    input_tree: str
    claimed_result_tree: str | None
    source_version_digest: str | None
    risk_codes: tuple[str, ...]
    attempts: tuple[CandidateAttempt, ...]


@dataclass(frozen=True)
class CandidateSelectionRequest:
    git_request: GitBaselineRequest
    proposal_context: ProposalContext
    now: str | datetime


__all__ = [
    "AttemptOutcome",
    "CandidateAttempt",
    "CandidateSelection",
    "CandidateSelectionRequest",
    "CandidateSource",
]
