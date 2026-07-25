"""Pure contracts for the isolated candidate-verification service.

These types intentionally contain no repository paths, tokens, model data, or
subprocess handles.  Git and command boundaries adapt into these explicit
outcomes before the service decides whether verification succeeded.
"""

from __future__ import annotations

from dataclasses import dataclass

from ai_merge_platform.contracts import CandidateRecord


@dataclass(frozen=True)
class PatchApplicationResult:
    """The only accepted outcome from an isolated patch applier."""

    success: bool
    observed_result_tree: str | None
    reason_code: str | None


@dataclass(frozen=True)
class CheckResult:
    """A normalized, explicit outcome of one required verification check."""

    status: str
    reason_code: str | None


@dataclass(frozen=True)
class VerificationCheck:
    """A policy-frozen command descriptor passed to a trusted runner."""

    name: str
    argv: tuple[str, ...]
    cwd: str
    timeout_seconds: float
    output_limit_bytes: int


@dataclass(frozen=True)
class VerificationContext:
    """Trusted inputs used to verify one candidate on its exact preimage."""

    candidate: CandidateRecord
    left_tree: str
    required_checks: tuple[VerificationCheck, ...]
    trusted_producer: str


@dataclass(frozen=True)
class CandidateVerificationReport:
    """A local result whose success is intentionally strict and explicit."""

    status: str
    reason_code: str | None
    claimed_result_tree: str | None
    observed_result_tree: str | None
    check_results: tuple[CheckResult, ...]
    trusted_producer: str


__all__ = [
    "CandidateVerificationReport",
    "CheckResult",
    "PatchApplicationResult",
    "VerificationCheck",
    "VerificationContext",
]
