"""Fixed-order, fail-closed candidate selection without external writes."""

from __future__ import annotations

from collections.abc import Callable

from ai_merge_platform.contracts import (
    CandidateRecord,
    ContractValidationError,
    canonical_json_bytes,
    sha256_hex,
)
from ai_merge_platform.model.patch import PatchPrecheckError, precheck_unified_diff_patch
from ai_merge_platform.model.service import proposal_context_failure, propose
from ai_merge_platform.model.transport import ModelTransport

from .contracts import CandidateAttempt, CandidateSelection, CandidateSelectionRequest
from .git_baseline import GitBaselineRequest, GitBaselineResult, generate_git_baseline


class CandidateSelectionError(ValueError):
    """Raised only when no authoritative abstention can be safely bound."""


GitBaselineAdapter = Callable[[GitBaselineRequest], GitBaselineResult]
ModelProposer = Callable[..., CandidateRecord]


def select_candidate(
    request: CandidateSelectionRequest,
    *,
    git_baseline: GitBaselineAdapter = generate_git_baseline,
    model_proposer: ModelProposer = propose,
    transport: ModelTransport | None = None,
) -> CandidateSelection:
    """Select Git, then Mergiraf's disabled slot, then model or abstain."""

    _validate_request(request)
    context = request.proposal_context
    context_failure = proposal_context_failure(context, now=request.now)
    if context_failure is not None:
        return _abstain(context, context_failure, ())

    try:
        baseline = git_baseline(request.git_request)
    except Exception:
        return _abstain(
            context,
            "git_baseline_unavailable",
            (
                CandidateAttempt(
                    source="git",
                    outcome="unavailable",
                    reason_codes=("git_baseline_unavailable",),
                    claimed_result_tree=None,
                    source_version_digest=None,
                ),
            ),
        )

    git_digest = _git_version_digest(baseline) if isinstance(baseline, GitBaselineResult) else None
    git_failure = _baseline_failure(context, baseline)
    if git_failure is not None:
        return _abstain(
            context,
            git_failure,
            (
                CandidateAttempt(
                    source="git",
                    outcome="rejected",
                    reason_codes=(git_failure,),
                    claimed_result_tree=(
                        baseline.result_tree_oid
                        if isinstance(baseline, GitBaselineResult)
                        else None
                    ),
                    source_version_digest=git_digest,
                ),
            ),
        )

    if baseline.status == "clean":
        try:
            record = _git_candidate(context, baseline)
        except (ContractValidationError, PatchPrecheckError, TypeError, ValueError):
            return _abstain(
                context,
                "git_patch_invalid",
                (
                    CandidateAttempt(
                        source="git",
                        outcome="rejected",
                        reason_codes=("git_patch_invalid",),
                        claimed_result_tree=baseline.result_tree_oid,
                        source_version_digest=git_digest,
                    ),
                ),
            )
        return CandidateSelection(
            record=record,
            source="git",
            input_tree=context.left.tree,
            claimed_result_tree=baseline.result_tree_oid,
            source_version_digest=git_digest,
            risk_codes=(),
            attempts=(
                CandidateAttempt(
                    source="git",
                    outcome="selected",
                    reason_codes=(),
                    claimed_result_tree=baseline.result_tree_oid,
                    source_version_digest=git_digest,
                ),
            ),
        )

    attempts = (
        CandidateAttempt(
            source="git",
            outcome="rejected",
            reason_codes=("git_conflicted",),
            claimed_result_tree=baseline.result_tree_oid,
            source_version_digest=git_digest,
        ),
        CandidateAttempt(
            source="mergiraf",
            outcome="unavailable",
            reason_codes=("mergiraf_disabled_legal",),
            claimed_result_tree=None,
            source_version_digest=None,
        ),
    )
    if transport is None:
        return _abstain(context, "model_transport_unavailable", attempts)

    try:
        record = model_proposer(context, transport=transport, now=request.now)
    except Exception:
        return _abstain(
            context,
            "model_candidate_invalid",
            attempts
            + (
                CandidateAttempt(
                    source="model",
                    outcome="rejected",
                    reason_codes=("model_candidate_invalid",),
                    claimed_result_tree=None,
                    source_version_digest=context.provider_config_fingerprint,
                ),
            ),
        )
    if not isinstance(record, CandidateRecord):
        return _abstain(
            context,
            "model_candidate_invalid",
            attempts
            + (
                CandidateAttempt(
                    source="model",
                    outcome="rejected",
                    reason_codes=("model_candidate_invalid",),
                    claimed_result_tree=None,
                    source_version_digest=context.provider_config_fingerprint,
                ),
            ),
        )
    if record.decision == "abstain":
        reason_code = record.reason_code or "model_abstained"
        return _abstain(
            context,
            reason_code,
            attempts
            + (
                CandidateAttempt(
                    source="model",
                    outcome="abstained",
                    reason_codes=(reason_code,),
                    claimed_result_tree=None,
                    source_version_digest=context.provider_config_fingerprint,
                ),
            ),
        )
    try:
        _validate_model_candidate(context, record)
    except Exception:
        return _abstain(
            context,
            "model_candidate_invalid",
            attempts
            + (
                CandidateAttempt(
                    source="model",
                    outcome="rejected",
                    reason_codes=("model_candidate_invalid",),
                    claimed_result_tree=record.claimed_result_tree,
                    source_version_digest=context.provider_config_fingerprint,
                ),
            ),
        )
    return CandidateSelection(
        record=record,
        source="model",
        input_tree=context.left.tree,
        claimed_result_tree=record.claimed_result_tree,
        source_version_digest=context.provider_config_fingerprint,
        risk_codes=("git_conflicted", "mergiraf_disabled_legal"),
        attempts=attempts
        + (
            CandidateAttempt(
                source="model",
                outcome="selected",
                reason_codes=(),
                claimed_result_tree=record.claimed_result_tree,
                source_version_digest=context.provider_config_fingerprint,
            ),
        ),
    )


def _validate_request(request: object) -> None:
    if not isinstance(request, CandidateSelectionRequest):
        raise CandidateSelectionError("CandidateSelectionRequest is required")
    if not isinstance(request.git_request, GitBaselineRequest):
        raise CandidateSelectionError("git_request must be a GitBaselineRequest")


def _baseline_failure(context: object, baseline: object) -> str | None:
    if not isinstance(baseline, GitBaselineResult):
        return "git_baseline_invalid"
    if baseline.base != context.base or baseline.left != context.left or baseline.right != context.right:
        return "git_binding_mismatch"
    if baseline.status not in {"clean", "conflicted"}:
        return "git_baseline_invalid"
    if baseline.status == "clean" and baseline.result_patch is None:
        return "git_patch_missing"
    if baseline.status == "conflicted" and baseline.result_patch is not None:
        return "git_conflict_patch_present"
    return None


def _git_candidate(context: object, baseline: GitBaselineResult) -> CandidateRecord:
    if not isinstance(baseline.result_patch, str) or not baseline.result_patch:
        raise ValueError("Git result patch is empty")
    precheck_unified_diff_patch(baseline.result_patch, context.path_closure)
    return CandidateRecord.from_dict(
        {
            "schema_version": "v1",
            "decision": "candidate",
            "base": _revision_dict(context.base),
            "left": _revision_dict(context.left),
            "right": _revision_dict(context.right),
            "evidence_manifest_digest": context.evidence_manifest_digest,
            "intent_digest": context.intent_digest,
            "policy_digest": context.policy_digest,
            "preimage_tree": context.left.tree,
            "claimed_result_tree": baseline.result_tree_oid,
            "patch_format": "unified-diff",
            "patch": baseline.result_patch,
            "patch_sha256": sha256_hex(baseline.result_patch.encode("utf-8")),
        }
    )


def _validate_model_candidate(context: object, record: object) -> None:
    if not isinstance(record, CandidateRecord) or record.decision != "candidate":
        raise ValueError("model proposer did not return a candidate")
    if (
        record.base != context.base
        or record.left != context.left
        or record.right != context.right
        or record.evidence_manifest_digest != context.evidence_manifest_digest
        or record.intent_digest != context.intent_digest
        or record.policy_digest != context.policy_digest
        or record.patch is None
    ):
        raise ValueError("model candidate binding mismatch")
    precheck_unified_diff_patch(record.patch, context.path_closure)


def _abstain(
    context: object,
    reason_code: str,
    attempts: tuple[CandidateAttempt, ...],
) -> CandidateSelection:
    try:
        record = CandidateRecord.from_dict(
            {
                "schema_version": "v1",
                "decision": "abstain",
                "base": _revision_dict(context.base),
                "left": _revision_dict(context.left),
                "right": _revision_dict(context.right),
                "evidence_manifest_digest": context.evidence_manifest_digest,
                "intent_digest": context.intent_digest,
                "policy_digest": context.policy_digest,
                "reason_code": reason_code,
            }
        )
    except (AttributeError, ContractValidationError, TypeError, ValueError) as error:
        raise CandidateSelectionError("cannot safely bind an abstention") from error
    return CandidateSelection(
        record=record,
        source="abstain",
        input_tree=context.left.tree,
        claimed_result_tree=None,
        source_version_digest=None,
        risk_codes=tuple(
            sorted(
                {reason_code, *(
                    code for attempt in attempts for code in attempt.reason_codes
                )}
            )
        ),
        attempts=attempts,
    )


def _git_version_digest(baseline: GitBaselineResult) -> str:
    return sha256_hex(
        canonical_json_bytes(
            {
                "git_version": baseline.git_version,
                "strategy": baseline.strategy,
                "strategy_options": list(baseline.strategy_options),
                "configuration_mode": baseline.configuration_mode,
            }
        )
    )


def _revision_dict(revision: object) -> dict[str, str]:
    return {"commit": revision.commit, "tree": revision.tree}


__all__ = ["CandidateSelectionError", "select_candidate"]
