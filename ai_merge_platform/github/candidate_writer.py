"""Pure, fail-closed planning boundary for a future candidate bot writer.

This module does not call GitHub, Git, subprocesses, filesystems, networks, or
credential providers.  A separately authorized publisher may consume only a
``ready`` plan after it revalidates remote state.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re

from ai_merge_platform.contracts import CandidateRecord, Revision, canonical_json_bytes, sha256_hex
from ai_merge_platform.github.shadow import PullRequestEvent, ShadowHandoffDecision
from ai_merge_platform.verify.report import VerificationReport


_IDENTITY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,254}$")
_ACTOR_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,38}$")
_DISPATCH_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
_OID_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")


@dataclass(frozen=True)
class CandidateWriteRequest:
    """Bounded inputs for an in-memory candidate publication plan.

    The expected destination fields represent trusted control-plane
    configuration injected by a future adapter.  They are deliberately not
    URLs, credentials, raw payloads, or mutable Git references.
    """

    shadow_handoff: object
    candidate: object
    verification_report: object
    trigger_event: object
    trigger_actor: object
    trigger_is_maintainer: object
    dispatch_id: object
    dispatch_timestamp: object
    expected_upstream_repository_identity: object
    expected_bot_fork_repository_identity: object
    expected_base_branch: object
    candidate_branch_prefix: object


@dataclass(frozen=True)
class CandidateWritePlan:
    """A minimal, raw-data-free plan for a future draft-PR publisher."""

    status: str
    reason_code: str | None
    dispatch_id: str | None
    dispatch_timestamp: str | None
    trigger_actor: str | None
    upstream_repository_identity: str | None
    bot_fork_repository_identity: str | None
    target_base_branch: str | None
    source_pull_number: int | None
    source_base_sha: str | None
    source_head_sha: str | None
    candidate_digest: str | None
    verification_report_digest: str | None
    evidence_manifest_digest: str | None
    intent_digest: str | None
    policy_digest: str | None
    patch_sha256: str | None
    base: Revision | None
    left: Revision | None
    right: Revision | None
    parent_commit: str | None
    expected_result_tree: str | None
    draft_branch: str | None
    draft_pr_title: str | None


def plan_candidate_write(request: object) -> CandidateWritePlan:
    """Return a deterministic plan only for one fully bound maintainer dispatch."""

    try:
        if not isinstance(request, CandidateWriteRequest):
            return _abstain("INVALID_CANDIDATE_WRITE_REQUEST")
        if request.trigger_event != "workflow_dispatch":
            return _abstain("TRIGGER_NOT_EXPLICIT_DISPATCH")
        actor = _actor(request.trigger_actor)
        if request.trigger_is_maintainer is not True:
            return _abstain("TRIGGER_ACTOR_UNTRUSTED")
        dispatch_id = _dispatch_id(request.dispatch_id)
        dispatch_timestamp = _timestamp(request.dispatch_timestamp)
        upstream = _identity(request.expected_upstream_repository_identity)
        bot_fork = _identity(request.expected_bot_fork_repository_identity)
        if bot_fork == upstream:
            return _abstain("BOT_FORK_INVALID")
        base_branch = _branch(request.expected_base_branch)
        prefix = _branch_prefix(request.candidate_branch_prefix)
        candidate = _candidate(request.candidate)
        report = _report(request.verification_report, candidate, upstream)
        handoff = _handoff(request.shadow_handoff, candidate, report, upstream, base_branch)
        candidate_digest = _candidate_digest(candidate)
        if handoff.candidate_digest != candidate_digest:
            return _abstain("CANDIDATE_DIGEST_MISMATCH")
        if handoff.verification_report_digest != report.digest:
            return _abstain("VERIFICATION_REPORT_DIGEST_MISMATCH")
        assert handoff.event is not None
        digest_prefix = candidate_digest[:12]
        draft_branch = f"{prefix}/{digest_prefix}"
        title = f"AI Merge candidate {digest_prefix}"
        return CandidateWritePlan(
            status="ready",
            reason_code=None,
            dispatch_id=dispatch_id,
            dispatch_timestamp=dispatch_timestamp,
            trigger_actor=actor,
            upstream_repository_identity=upstream,
            bot_fork_repository_identity=bot_fork,
            target_base_branch=base_branch,
            source_pull_number=handoff.event.number,
            source_base_sha=handoff.event.base_sha,
            source_head_sha=handoff.event.head_sha,
            candidate_digest=candidate_digest,
            verification_report_digest=report.digest,
            evidence_manifest_digest=candidate.evidence_manifest_digest,
            intent_digest=candidate.intent_digest,
            policy_digest=candidate.policy_digest,
            patch_sha256=candidate.patch_sha256,
            base=candidate.base,
            left=candidate.left,
            right=candidate.right,
            parent_commit=candidate.left.commit,
            expected_result_tree=candidate.claimed_result_tree,
            draft_branch=draft_branch,
            draft_pr_title=title,
        )
    except (AttributeError, TypeError, ValueError):
        return _abstain("INVALID_CANDIDATE_WRITE_REQUEST")


def _handoff(
    value: object,
    candidate: CandidateRecord,
    report: VerificationReport,
    upstream: str,
    base_branch: str,
) -> ShadowHandoffDecision:
    if not isinstance(value, ShadowHandoffDecision):
        raise ValueError("handoff type")
    if value.status != "ready" or value.reason_code is not None or not isinstance(value.event, PullRequestEvent):
        raise ValueError("handoff is not ready")
    event = value.event
    if (
        event.repository_identity != upstream
        or event.base_ref != base_branch
        or event.head_sha != candidate.left.commit
        or event.base_sha != candidate.right.commit
        or value.candidate_digest != _candidate_digest(candidate)
        or value.verification_report_digest != report.digest
    ):
        raise ValueError("handoff binding")
    return value


def _candidate(value: object) -> CandidateRecord:
    if not isinstance(value, CandidateRecord) or value.decision != "candidate":
        raise ValueError("candidate type")
    if (
        value.preimage_tree != value.left.tree
        or value.claimed_result_tree is None
        or value.patch_sha256 is None
        or value.patch is None
        or value.patch_format != "unified-diff"
    ):
        raise ValueError("candidate incomplete")
    _revision(value.base)
    _revision(value.left)
    _revision(value.right)
    if not _OID_RE.fullmatch(value.preimage_tree) or not _OID_RE.fullmatch(value.claimed_result_tree):
        raise ValueError("candidate tree")
    for digest in (
        value.evidence_manifest_digest,
        value.intent_digest,
        value.policy_digest,
        value.patch_sha256,
    ):
        if not isinstance(digest, str) or _DIGEST_RE.fullmatch(digest) is None:
            raise ValueError("candidate digest")
    if sha256_hex(value.patch.encode("utf-8")) != value.patch_sha256:
        raise ValueError("candidate patch digest")
    return value


def _report(value: object, candidate: CandidateRecord, upstream: str) -> VerificationReport:
    if not isinstance(value, VerificationReport):
        raise ValueError("report type")
    if value.status != "success" or value.reason_code is not None or value.repository_identity != upstream:
        raise ValueError("report status")
    if (
        value.candidate_digest != _candidate_digest(candidate)
        or (value.base, value.left, value.right) != (candidate.base, candidate.left, candidate.right)
        or value.evidence_manifest_digest != candidate.evidence_manifest_digest
        or value.evidence_artifact_digest != candidate.evidence_manifest_digest
        or value.intent_digest != candidate.intent_digest
        or value.policy_digest != candidate.policy_digest
        or value.patch_sha256 != candidate.patch_sha256
        or value.claimed_result_tree != candidate.claimed_result_tree
        or value.observed_result_tree != candidate.claimed_result_tree
    ):
        raise ValueError("report binding")
    return value


def _candidate_digest(candidate: CandidateRecord) -> str:
    return sha256_hex(
        canonical_json_bytes(
            {
                "schema_version": candidate.schema_version,
                "decision": candidate.decision,
                "base": _revision_dict(candidate.base),
                "left": _revision_dict(candidate.left),
                "right": _revision_dict(candidate.right),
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


def _identity(value: object) -> str:
    if not isinstance(value, str) or _IDENTITY_RE.fullmatch(value) is None:
        raise ValueError("repository identity")
    return value


def _actor(value: object) -> str:
    if not isinstance(value, str) or _ACTOR_RE.fullmatch(value) is None:
        raise ValueError("trigger actor")
    return value


def _dispatch_id(value: object) -> str:
    if not isinstance(value, str) or _DISPATCH_ID_RE.fullmatch(value) is None:
        raise ValueError("dispatch id")
    return value


def _timestamp(value: object) -> str:
    if not isinstance(value, str) or not value.endswith("Z") or len(value.encode("utf-8")) > 64:
        raise ValueError("dispatch timestamp")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as error:
        raise ValueError("dispatch timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("dispatch timestamp")
    return value


def _branch(value: object) -> str:
    if not isinstance(value, str) or _BRANCH_RE.fullmatch(value) is None or ".." in value:
        raise ValueError("branch")
    return value


def _branch_prefix(value: object) -> str:
    prefix = _branch(value)
    if any(part in {"", ".", ".."} for part in prefix.split("/")):
        raise ValueError("branch prefix")
    return prefix


def _revision(value: object) -> None:
    if not isinstance(value, Revision) or not _OID_RE.fullmatch(value.commit) or not _OID_RE.fullmatch(value.tree):
        raise ValueError("revision")


def _revision_dict(value: Revision) -> dict[str, str]:
    return {"commit": value.commit, "tree": value.tree}


def _abstain(reason_code: str) -> CandidateWritePlan:
    return CandidateWritePlan(
        status="abstain",
        reason_code=reason_code,
        dispatch_id=None,
        dispatch_timestamp=None,
        trigger_actor=None,
        upstream_repository_identity=None,
        bot_fork_repository_identity=None,
        target_base_branch=None,
        source_pull_number=None,
        source_base_sha=None,
        source_head_sha=None,
        candidate_digest=None,
        verification_report_digest=None,
        evidence_manifest_digest=None,
        intent_digest=None,
        policy_digest=None,
        patch_sha256=None,
        base=None,
        left=None,
        right=None,
        parent_commit=None,
        expected_result_tree=None,
        draft_branch=None,
        draft_pr_title=None,
    )


__all__ = ["CandidateWritePlan", "CandidateWriteRequest", "plan_candidate_write"]
