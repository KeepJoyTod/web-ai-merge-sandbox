"""Fail-closed orchestration for isolated candidate verification.

The service does not execute Git or process commands itself.  It receives
injected boundaries and accepts only their explicit result contracts, keeping
the decision logic deterministic and easy to test.
"""

from __future__ import annotations

from typing import Protocol

from ai_merge_platform.contracts import CandidateRecord

from .contracts import (
    CandidateVerificationReport,
    CheckResult,
    PatchApplicationResult,
    VerificationCheck,
    VerificationContext,
)


class IsolatedPatchApplier(Protocol):
    """Applies a candidate only in a disposable isolated worktree."""

    def apply(self, candidate: CandidateRecord) -> PatchApplicationResult:
        """Return an explicit patch application result."""


class CheckRunner(Protocol):
    """Runs one policy-frozen check and returns its explicit outcome."""

    def run(self, check: VerificationCheck) -> CheckResult | None:
        """Return ``None`` only when no trustworthy result exists."""


def verify_candidate(
    context: object,
    *,
    applier: IsolatedPatchApplier,
    runner: CheckRunner,
) -> CandidateVerificationReport:
    """Verify a candidate or return an explicit failure report.

    A claimed result tree remains diagnostic information only.  It can never
    supply the observed tree or turn a failed/missing check into success.
    """

    if not isinstance(context, VerificationContext):
        return _failure(None, None, (), "INVALID_CONTEXT", "unknown")
    candidate = context.candidate
    claimed_tree = (
        candidate.claimed_result_tree
        if isinstance(candidate, CandidateRecord)
        else None
    )
    if not isinstance(candidate, CandidateRecord) or candidate.decision != "candidate":
        return _failure(claimed_tree, None, (), "INVALID_CANDIDATE", context.trusted_producer)
    if candidate.preimage_tree != context.left_tree:
        return _failure(claimed_tree, None, (), "PREIMAGE_TREE_MISMATCH", context.trusted_producer)
    if not _valid_context_metadata(context):
        return _failure(claimed_tree, None, (), "INVALID_CONTEXT", context.trusted_producer)

    try:
        applied = applier.apply(candidate)
    except Exception:
        return _failure(claimed_tree, None, (), "PATCH_APPLY_FAILED", context.trusted_producer)
    if not isinstance(applied, PatchApplicationResult) or applied.success is not True:
        return _failure(claimed_tree, None, (), "PATCH_APPLY_FAILED", context.trusted_producer)
    if not _tree_id(applied.observed_result_tree):
        return _failure(
            claimed_tree,
            None,
            (),
            "OBSERVED_RESULT_TREE_MISSING",
            context.trusted_producer,
        )

    observed_tree = applied.observed_result_tree
    check_results: list[CheckResult] = []
    for check in context.required_checks:
        try:
            result = runner.run(check)
        except Exception:
            return _failure(
                claimed_tree,
                observed_tree,
                tuple(check_results),
                "CHECK_FAILED",
                context.trusted_producer,
            )
        if not isinstance(result, CheckResult):
            return _failure(
                claimed_tree,
                observed_tree,
                tuple(check_results),
                "REQUIRED_CHECK_MISSING",
                context.trusted_producer,
            )
        check_results.append(result)
        if result.status != "success":
            reason = "CHECK_TIMEOUT" if result.reason_code == "timeout" else "CHECK_FAILED"
            return _failure(
                claimed_tree,
                observed_tree,
                tuple(check_results),
                reason,
                context.trusted_producer,
            )

    return CandidateVerificationReport(
        status="success",
        reason_code=None,
        claimed_result_tree=claimed_tree,
        observed_result_tree=observed_tree,
        check_results=tuple(check_results),
        trusted_producer=context.trusted_producer,
    )


def _valid_context_metadata(context: VerificationContext) -> bool:
    if not isinstance(context.left_tree, str) or not _tree_id(context.left_tree):
        return False
    if not isinstance(context.required_checks, tuple) or not context.required_checks:
        return False
    if not isinstance(context.trusted_producer, str) or not context.trusted_producer:
        return False
    names: set[str] = set()
    for check in context.required_checks:
        if not isinstance(check, VerificationCheck) or not check.name or check.name in names:
            return False
        names.add(check.name)
    return True


def _tree_id(value: object) -> bool:
    if not isinstance(value, str) or len(value) not in {40, 64}:
        return False
    return all(character in "0123456789abcdef" for character in value)


def _failure(
    claimed_tree: str | None,
    observed_tree: str | None,
    check_results: tuple[CheckResult, ...],
    reason_code: str,
    trusted_producer: str,
) -> CandidateVerificationReport:
    return CandidateVerificationReport(
        status="failure",
        reason_code=reason_code,
        claimed_result_tree=claimed_tree,
        observed_result_tree=observed_tree,
        check_results=check_results,
        trusted_producer=trusted_producer,
    )


__all__ = ["CheckRunner", "IsolatedPatchApplier", "verify_candidate"]
