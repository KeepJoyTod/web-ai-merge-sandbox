"""Pure, fail-closed adaptation for one GitHub pull-request Shadow handoff.

This module neither calls GitHub nor executes repository code.  A trusted
workflow adapter may pass a raw event projection into this boundary, which
returns only an in-memory ``ready`` or ``abstain`` decision for a later,
separately trusted publisher.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re

from ai_merge_platform.contracts import (
    CandidateRecord,
    ContractValidationError,
    EvidenceManifest,
    Revision,
    canonical_json_bytes,
    sha256_hex,
)
from ai_merge_platform.model.contracts import ProposalContext
from ai_merge_platform.verify.report import VerificationReport


_IDENTITY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_OID_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
_ALLOWED_ACTIONS = frozenset({"opened", "reopened", "synchronize"})


class ShadowHandoffError(ValueError):
    """Raised internally for a controlled, non-sensitive abstention reason."""

    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


@dataclass(frozen=True)
class PullRequestEvent:
    """The bounded event projection used by the Shadow control plane."""

    repository_identity: str
    number: int
    base_ref: str
    base_sha: str
    head_sha: str
    head_repository_identity: str
    is_fork: bool


@dataclass(frozen=True)
class ShadowHandoffDecision:
    """A data-only result; it conveys no authority to write GitHub state."""

    status: str
    reason_code: str | None
    event: PullRequestEvent | None
    candidate_digest: str | None
    verification_report_digest: str | None


def evaluate_shadow_handoff(
    event_payload: object,
    *,
    proposal_context: object,
    candidate: object,
    verification_report: object,
    expected_repository_identity: object,
    expected_base_ref: object,
    trusted_verifier: object,
) -> ShadowHandoffDecision:
    """Validate a PR event and bound evidence before a Shadow artifact handoff.

    Invalid, stale, mismatched, or untrusted inputs always return ``abstain``.
    The result contains no token, URL, patch, prompt, or raw event payload.
    A fork is an untrusted source, but not by itself an abstention:
    this pure layer possesses neither model secrets nor a GitHub write token.
    """

    event: PullRequestEvent | None = None
    candidate_digest: str | None = None
    report_digest: str | None = None
    try:
        expected_identity = _repository_identity(expected_repository_identity, "expected repository")
        expected_ref = _branch_name(expected_base_ref, "expected base ref")
        verifier = _bounded_text(trusted_verifier, "trusted verifier", 256)
        event = _event(event_payload)
        if event.repository_identity != expected_identity:
            raise ShadowHandoffError("EVENT_REPOSITORY_MISMATCH")
        if event.base_ref != expected_ref:
            raise ShadowHandoffError("EVENT_BASE_REF_MISMATCH")
        if not isinstance(candidate, CandidateRecord) or candidate.decision != "candidate":
            raise ShadowHandoffError("CANDIDATE_INVALID")
        _candidate_is_well_formed(candidate)
        if event.head_sha != candidate.left.commit:
            raise ShadowHandoffError("EVENT_HEAD_STALE")
        if event.base_sha != candidate.right.commit:
            raise ShadowHandoffError("EVENT_BASE_STALE")
        candidate_digest = _candidate_digest(candidate)
        _context_matches_candidate(proposal_context, candidate, expected_identity)
        _report_matches_handoff(verification_report, candidate, candidate_digest, verifier)
        assert isinstance(verification_report, VerificationReport)
        report_digest = verification_report.digest
        return ShadowHandoffDecision(
            status="ready",
            reason_code=None,
            event=event,
            candidate_digest=candidate_digest,
            verification_report_digest=report_digest,
        )
    except ShadowHandoffError as error:
        return _abstain(error.reason_code, event, candidate_digest, report_digest)
    except (AttributeError, ContractValidationError, TypeError, ValueError, UnicodeError):
        return _abstain("INVALID_SHADOW_HANDOFF", event, candidate_digest, report_digest)


def _event(value: object) -> PullRequestEvent:
    payload = _mapping(value, "event")
    if payload.get("action") not in _ALLOWED_ACTIONS:
        raise ShadowHandoffError("UNSUPPORTED_EVENT_ACTION")
    repository = _mapping(payload.get("repository"), "event repository")
    pull_request = _mapping(payload.get("pull_request"), "pull request")
    repository_identity = _repository_identity(repository.get("full_name"), "event repository")
    number = pull_request.get("number")
    if type(number) is not int or number <= 0:
        raise ShadowHandoffError("INVALID_PULL_REQUEST_EVENT")
    base = _mapping(pull_request.get("base"), "pull request base")
    head = _mapping(pull_request.get("head"), "pull request head")
    base_repository = _mapping(base.get("repo"), "pull request base repository")
    head_repository = _mapping(head.get("repo"), "pull request head repository")
    if _repository_identity(base_repository.get("full_name"), "base repository") != repository_identity:
        raise ShadowHandoffError("INVALID_PULL_REQUEST_EVENT")
    return PullRequestEvent(
        repository_identity=repository_identity,
        number=number,
        base_ref=_branch_name(base.get("ref"), "base ref"),
        base_sha=_oid(base.get("sha"), "base sha"),
        head_sha=_oid(head.get("sha"), "head sha"),
        head_repository_identity=_repository_identity(head_repository.get("full_name"), "head repository"),
        is_fork=_repository_identity(head_repository.get("full_name"), "head repository")
        != repository_identity,
    )


def _context_matches_candidate(
    context: object, candidate: CandidateRecord, expected_identity: str
) -> None:
    if not isinstance(context, ProposalContext):
        raise ShadowHandoffError("PROPOSAL_CONTEXT_INVALID")
    if not all(isinstance(revision, Revision) for revision in (context.base, context.left, context.right)):
        raise ShadowHandoffError("PROPOSAL_CONTEXT_INVALID")
    if (context.base, context.left, context.right) != (candidate.base, candidate.left, candidate.right):
        raise ShadowHandoffError("REVISION_BINDING_MISMATCH")
    manifest = context.evidence_manifest
    if not isinstance(manifest, EvidenceManifest):
        raise ShadowHandoffError("PROPOSAL_CONTEXT_INVALID")
    if (
        manifest.repository_identity != expected_identity
        or (manifest.base, manifest.left, manifest.right)
        != (candidate.base, candidate.left, candidate.right)
    ):
        raise ShadowHandoffError("EVIDENCE_BINDING_MISMATCH")
    if context.evidence_manifest_digest != context.trusted_evidence_manifest_digest:
        raise ShadowHandoffError("EVIDENCE_BINDING_MISMATCH")
    if _evidence_manifest_digest(manifest) != context.evidence_manifest_digest:
        raise ShadowHandoffError("EVIDENCE_BINDING_MISMATCH")
    if candidate.evidence_manifest_digest != context.evidence_manifest_digest:
        raise ShadowHandoffError("EVIDENCE_BINDING_MISMATCH")
    if context.intent_digest != candidate.intent_digest or manifest.intent_digest != candidate.intent_digest:
        raise ShadowHandoffError("INTENT_BINDING_MISMATCH")
    if context.policy_digest != candidate.policy_digest or manifest.policy_digest != candidate.policy_digest:
        raise ShadowHandoffError("POLICY_BINDING_MISMATCH")
    if context.evidence_artifact_digest != context.trusted_evidence_artifact_digest:
        raise ShadowHandoffError("EVIDENCE_BINDING_MISMATCH")
    _artifact_digest_matches(context.evidence_artifact_manifest, context.evidence_artifact_digest)


def _report_matches_handoff(
    report: object,
    candidate: CandidateRecord,
    candidate_digest: str,
    trusted_verifier: str,
) -> None:
    if not isinstance(report, VerificationReport):
        raise ShadowHandoffError("VERIFICATION_REPORT_INVALID")
    if report.status != "success" or report.reason_code is not None:
        raise ShadowHandoffError("VERIFICATION_NOT_SUCCESS")
    if report.trusted_producer != trusted_verifier:
        raise ShadowHandoffError("VERIFIER_UNTRUSTED")
    if (
        report.candidate_digest != candidate_digest
        or (report.base, report.left, report.right)
        != (candidate.base, candidate.left, candidate.right)
        or report.evidence_manifest_digest != candidate.evidence_manifest_digest
        or report.evidence_artifact_digest != candidate.evidence_manifest_digest
        or report.intent_digest != candidate.intent_digest
        or report.policy_digest != candidate.policy_digest
        or report.patch_sha256 != candidate.patch_sha256
        or report.claimed_result_tree != candidate.claimed_result_tree
        or report.observed_result_tree != candidate.claimed_result_tree
    ):
        raise ShadowHandoffError("VERIFICATION_BINDING_MISMATCH")


def _artifact_digest_matches(value: object, expected: object) -> None:
    data = _mapping(value, "evidence artifact manifest")
    claimed = data.get("artifact_digest")
    if not isinstance(claimed, str) or not _DIGEST_RE.fullmatch(claimed):
        raise ShadowHandoffError("EVIDENCE_BINDING_MISMATCH")
    payload = {key: item for key, item in data.items() if key != "artifact_digest"}
    try:
        actual = sha256_hex(canonical_json_bytes(payload))
    except ContractValidationError as error:
        raise ShadowHandoffError("EVIDENCE_BINDING_MISMATCH") from error
    if actual != claimed or claimed != expected:
        raise ShadowHandoffError("EVIDENCE_BINDING_MISMATCH")


def _candidate_is_well_formed(candidate: CandidateRecord) -> None:
    if candidate.preimage_tree != candidate.left.tree or candidate.patch_sha256 is None:
        raise ShadowHandoffError("CANDIDATE_INVALID")
    if candidate.claimed_result_tree is None:
        raise ShadowHandoffError("CANDIDATE_INVALID")
    if not _oid(candidate.claimed_result_tree, "candidate claimed tree"):
        raise ShadowHandoffError("CANDIDATE_INVALID")
    for revision in (candidate.base, candidate.left, candidate.right):
        if not isinstance(revision, Revision) or not _oid(revision.commit, "candidate commit") or not _oid(
            revision.tree, "candidate tree"
        ):
            raise ShadowHandoffError("CANDIDATE_INVALID")
    for digest in (
        candidate.evidence_manifest_digest,
        candidate.intent_digest,
        candidate.policy_digest,
        candidate.patch_sha256,
    ):
        if not isinstance(digest, str) or not _DIGEST_RE.fullmatch(digest):
            raise ShadowHandoffError("CANDIDATE_INVALID")


def _candidate_digest(candidate: CandidateRecord) -> str:
    return sha256_hex(
        canonical_json_bytes(
            {
                "schema_version": candidate.schema_version,
                "decision": candidate.decision,
                "base": _revision_payload(candidate.base),
                "left": _revision_payload(candidate.left),
                "right": _revision_payload(candidate.right),
                "evidence_manifest_digest": candidate.evidence_manifest_digest,
                "intent_digest": candidate.intent_digest,
                "policy_digest": candidate.policy_digest,
                "preimage_tree": candidate.preimage_tree,
                "claimed_result_tree": candidate.claimed_result_tree,
                "patch_format": candidate.patch_format,
                "patch_sha256": candidate.patch_sha256,
            }
        )
    )


def _evidence_manifest_digest(manifest: EvidenceManifest) -> str:
    return sha256_hex(
        canonical_json_bytes(
            {
                "schema_version": manifest.schema_version,
                "repository_identity": manifest.repository_identity,
                "git_object_format": manifest.git_object_format,
                "git_version": manifest.git_version,
                "base": _revision_payload(manifest.base),
                "left": _revision_payload(manifest.left),
                "right": _revision_payload(manifest.right),
                "policy_digest": manifest.policy_digest,
                "intent_digest": manifest.intent_digest,
            }
        )
    )


def _abstain(
    reason_code: str,
    event: PullRequestEvent | None,
    candidate_digest: str | None,
    report_digest: str | None,
) -> ShadowHandoffDecision:
    return ShadowHandoffDecision(
        status="abstain",
        reason_code=reason_code,
        event=event,
        candidate_digest=candidate_digest,
        verification_report_digest=report_digest,
    )


def _mapping(value: object, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise ShadowHandoffError("INVALID_PULL_REQUEST_EVENT")
    return value


def _repository_identity(value: object, label: str) -> str:
    if not isinstance(value, str) or _IDENTITY_RE.fullmatch(value) is None:
        raise ShadowHandoffError("INVALID_PULL_REQUEST_EVENT")
    return value


def _branch_name(value: object, label: str) -> str:
    if not isinstance(value, str) or not value or value.strip() != value or len(value) > 255:
        raise ShadowHandoffError("INVALID_PULL_REQUEST_EVENT")
    return value


def _oid(value: object, label: str) -> str:
    if not isinstance(value, str) or _OID_RE.fullmatch(value) is None:
        raise ShadowHandoffError("INVALID_PULL_REQUEST_EVENT")
    return value


def _bounded_text(value: object, label: str, maximum: int) -> str:
    if not isinstance(value, str) or not value or value.strip() != value or len(value.encode("utf-8")) > maximum:
        raise ShadowHandoffError("INVALID_SHADOW_HANDOFF")
    return value


def _revision_payload(revision: Revision) -> dict[str, str]:
    return {"commit": revision.commit, "tree": revision.tree}


__all__ = ["PullRequestEvent", "ShadowHandoffDecision", "evaluate_shadow_handoff"]
