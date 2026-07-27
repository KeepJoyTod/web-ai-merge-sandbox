"""Fail-closed, pure candidate-eligibility decisions.

This boundary evaluates only caller-provided evidence summaries.  It never
reads Git state, files, environment variables, credentials, or network data.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class EligibilityReason(str, Enum):
    """Machine-readable reasons that prevent AI candidate generation."""

    INVALID_INPUT = "invalid_input"
    DEPENDENCY_CONTEXT_MISSING = "dependency_context_missing"
    DEPENDENCY_CONTEXT_INCOMPLETE = "dependency_context_incomplete"
    DEPENDENCY_CONTEXT_UNKNOWN = "dependency_context_unknown"
    DEPENDENCY_CONTEXT_UNSAFE = "dependency_context_unsafe"
    SCOPE_MISSING = "scope_missing"
    SCOPE_INCOMPLETE = "scope_incomplete"
    SCOPE_UNKNOWN = "scope_unknown"
    SCOPE_UNSAFE = "scope_unsafe"
    CUSTOM_MERGE_DRIVER = "custom_merge_driver"
    CUSTOM_MERGE_DRIVER_UNKNOWN = "custom_merge_driver_unknown"
    HISTORY_UNKNOWN = "history_unknown"
    HISTORY_TRUNCATED = "history_truncated"
    HISTORY_UNSAFE = "history_unsafe"
    CONTENT_UNKNOWN = "content_unknown"
    CONTENT_EXCLUDED = "content_excluded"
    CONTENT_UNSAFE = "content_unsafe"
    PREFLIGHT_NOT_CLEAN = "preflight_not_clean"
    PREFLIGHT_PROVENANCE_UNTRUSTED = "preflight_provenance_untrusted"


@dataclass(frozen=True)
class CandidateEligibilityInput:
    """Complete evidence summary required before a model may propose a patch.

    Values intentionally remain wire-friendly strings.  The evaluator accepts
    only the documented safe values so future producer states fail closed.
    """

    dependency_context: str
    scope_completeness: str
    custom_merge_driver: str
    history: str
    content: str
    preflight_status: str
    preflight_provenance: str


@dataclass(frozen=True)
class CandidateEligibilityDecision:
    """A deterministic eligibility result with stable denial reason codes."""

    eligible: bool
    reason_codes: tuple[EligibilityReason, ...]


def evaluate_candidate_eligibility(
    evidence: CandidateEligibilityInput | object,
) -> CandidateEligibilityDecision:
    """Decide whether evidence is complete enough for a candidate proposal.

    Eligibility is intentionally narrower than general AI analysis.  A caller
    must provide complete dependency and scope context, no custom driver or
    content/history exclusion, and a clean preflight from the trusted isolated
    ``ort`` producer.  Any absent, unknown, unsupported, or malformed input is
    ineligible.
    """

    if not isinstance(evidence, CandidateEligibilityInput):
        return CandidateEligibilityDecision(
            eligible=False, reason_codes=(EligibilityReason.INVALID_INPUT,)
        )

    reasons = (
        _dependency_context_reason(evidence.dependency_context),
        _scope_reason(evidence.scope_completeness),
        _custom_driver_reason(evidence.custom_merge_driver),
        _history_reason(evidence.history),
        _content_reason(evidence.content),
        _preflight_reason(evidence.preflight_status),
        _preflight_provenance_reason(evidence.preflight_provenance),
    )
    reason_codes = tuple(reason for reason in reasons if reason is not None)
    return CandidateEligibilityDecision(
        eligible=not reason_codes,
        reason_codes=reason_codes,
    )


def _dependency_context_reason(value: object) -> EligibilityReason | None:
    if value == "complete":
        return None
    if value == "missing":
        return EligibilityReason.DEPENDENCY_CONTEXT_MISSING
    if value == "partial":
        return EligibilityReason.DEPENDENCY_CONTEXT_INCOMPLETE
    if value == "unknown":
        return EligibilityReason.DEPENDENCY_CONTEXT_UNKNOWN
    return EligibilityReason.DEPENDENCY_CONTEXT_UNSAFE


def _scope_reason(value: object) -> EligibilityReason | None:
    if value == "complete":
        return None
    if value == "missing":
        return EligibilityReason.SCOPE_MISSING
    if value == "partial":
        return EligibilityReason.SCOPE_INCOMPLETE
    if value == "unknown":
        return EligibilityReason.SCOPE_UNKNOWN
    return EligibilityReason.SCOPE_UNSAFE


def _custom_driver_reason(value: object) -> EligibilityReason | None:
    if value == "absent":
        return None
    if value == "detected":
        return EligibilityReason.CUSTOM_MERGE_DRIVER
    return EligibilityReason.CUSTOM_MERGE_DRIVER_UNKNOWN


def _history_reason(value: object) -> EligibilityReason | None:
    if value == "complete":
        return None
    if value in {"missing", "unknown"}:
        return EligibilityReason.HISTORY_UNKNOWN
    if value == "truncated":
        return EligibilityReason.HISTORY_TRUNCATED
    return EligibilityReason.HISTORY_UNSAFE


def _content_reason(value: object) -> EligibilityReason | None:
    if value == "complete":
        return None
    if value in {"missing", "unknown"}:
        return EligibilityReason.CONTENT_UNKNOWN
    if value == "excluded":
        return EligibilityReason.CONTENT_EXCLUDED
    return EligibilityReason.CONTENT_UNSAFE


def _preflight_reason(value: object) -> EligibilityReason | None:
    if value == "clean":
        return None
    return EligibilityReason.PREFLIGHT_NOT_CLEAN


def _preflight_provenance_reason(value: object) -> EligibilityReason | None:
    if value == "trusted_isolated_ort":
        return None
    return EligibilityReason.PREFLIGHT_PROVENANCE_UNTRUSTED


__all__ = [
    "CandidateEligibilityDecision",
    "CandidateEligibilityInput",
    "EligibilityReason",
    "evaluate_candidate_eligibility",
]
