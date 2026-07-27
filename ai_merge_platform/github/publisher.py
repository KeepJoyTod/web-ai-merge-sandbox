"""Trusted-control-plane authorization for a future bot-fork publisher.

This module deliberately has no HTTP, GitHub, Git, subprocess, credential, or
OIDC-token implementation.  A separately approved adapter must verify the
OIDC signature before constructing the bounded identity projection, re-read
remote state, perform at most one write after authorization, and return an
exact receipt for terminal recording.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
import sqlite3

from ai_merge_platform.contracts import Revision, canonical_json_bytes, sha256_hex
from ai_merge_platform.github.candidate_writer import CandidateWritePlan
from ai_merge_platform.github.replay import ReplayStore


_IDENTITY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,254}$")
_ACTOR_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,38}$")
_DISPATCH_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
_OID_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
_RUN_ID_RE = re.compile(r"^[0-9]{1,32}$")


@dataclass(frozen=True)
class TrustedIdentityProjection:
    issuer: object
    audience: object
    subject: object
    repository_identity: object
    workflow_ref: object
    workflow_sha: object
    actor: object
    actor_id: object
    run_id: object
    run_attempt: object
    issued_at: object
    expires_at: object


@dataclass(frozen=True)
class PublisherPolicy:
    expected_issuer: object
    expected_audience: object
    expected_subject: object
    expected_repository_identity: object
    expected_workflow_ref: object
    expected_workflow_sha: object
    allowed_actor_ids: object
    expected_upstream_repository_identity: object
    expected_bot_fork_repository_identity: object
    expected_base_branch: object
    expected_candidate_branch_prefix: object
    max_dispatch_age_seconds: object
    clock_skew_seconds: object


@dataclass(frozen=True)
class RemotePublicationState:
    upstream_repository_identity: object
    base_branch: object
    base_sha: object
    source_pull_number: object
    source_head_sha: object
    bot_fork_repository_identity: object
    draft_branch: object
    draft_branch_exists: object
    draft_pr_exists: object


@dataclass(frozen=True)
class PublicationAuthorizationRequest:
    plan: object
    identity: object
    policy: object
    remote_state: object
    now: object


@dataclass(frozen=True)
class PublicationAuthorization:
    status: str
    reason_code: str | None
    request_digest: str | None
    plan_digest: str | None
    authorization_digest: str | None
    expires_epoch: int | None
    plan: CandidateWritePlan | None


@dataclass(frozen=True)
class PublicationReceipt:
    upstream_repository_identity: object
    bot_fork_repository_identity: object
    target_base_branch: object
    draft_branch: object
    parent_commit: object
    published_commit: object
    branch_head_sha: object
    pr_head_sha: object
    pr_base_sha: object
    observed_result_tree: object
    draft_pr_number: object
    draft_pr_title: object
    is_draft: object


@dataclass(frozen=True)
class PublicationResult:
    status: str
    reason_code: str | None
    receipt_digest: str | None
    draft_pr_number: int | None


def authorize_candidate_publication(
    request: object,
    replay_store: ReplayStore,
) -> PublicationAuthorization:
    try:
        if not isinstance(request, PublicationAuthorizationRequest):
            return _abstain("INVALID_PUBLICATION_REQUEST")
        if not isinstance(replay_store, ReplayStore):
            return _abstain("REPLAY_STORE_INVALID")
        plan = _plan(request.plan)
        policy = _policy(request.policy, plan)
        identity, issued, expires = _identity_projection(request.identity, policy, plan)
        now = _timestamp(request.now)
        dispatch = _timestamp(plan.dispatch_timestamp)
        skew = policy.clock_skew_seconds
        max_age = policy.max_dispatch_age_seconds
        assert type(skew) is int and type(max_age) is int
        if now.timestamp() > expires.timestamp() or now.timestamp() + skew < issued.timestamp():
            return _abstain("IDENTITY_EXPIRED_OR_NOT_YET_VALID")
        if dispatch.timestamp() < issued.timestamp() - skew or dispatch.timestamp() > expires.timestamp():
            return _abstain("DISPATCH_IDENTITY_TIME_MISMATCH")
        if dispatch.timestamp() > now.timestamp() + skew:
            return _abstain("DISPATCH_IN_FUTURE")
        if now.timestamp() - dispatch.timestamp() > max_age:
            return _abstain("DISPATCH_EXPIRED")
        remote = _remote_state(request.remote_state, plan)
        plan_digest = _plan_digest(plan)
        request_digest = _request_digest(plan_digest, identity, policy, remote)
        expires_epoch = int(min(expires.timestamp(), dispatch.timestamp() + max_age))
        reservation = replay_store.reserve(
            plan.dispatch_id,
            request_digest,
            now_epoch=int(now.timestamp()),
            expires_epoch=expires_epoch,
        )
        if reservation.status != "reserved":
            return _abstain(reservation.reason_code or "REPLAY_RESERVATION_FAILED")
        authorization_digest = _authorization_digest(
            plan.dispatch_id,
            plan_digest,
            request_digest,
            expires_epoch,
        )
        return PublicationAuthorization(
            status="ready",
            reason_code=None,
            request_digest=request_digest,
            plan_digest=plan_digest,
            authorization_digest=authorization_digest,
            expires_epoch=expires_epoch,
            plan=plan,
        )
    except sqlite3.Error:
        return _abstain("REPLAY_STORE_UNAVAILABLE")
    except (AttributeError, TypeError, ValueError, UnicodeError):
        return _abstain("INVALID_PUBLICATION_REQUEST")


def finalize_candidate_publication(
    authorization: object,
    receipt: object,
    replay_store: ReplayStore,
    *,
    completed_at: object,
) -> PublicationResult:
    try:
        completed = _timestamp(completed_at)
    except (TypeError, ValueError, UnicodeError):
        return PublicationResult("failure", "COMPLETION_TIME_INVALID", None, None)
    if (
        not isinstance(authorization, PublicationAuthorization)
        or authorization.status != "ready"
        or authorization.reason_code is not None
        or authorization.plan is None
        or authorization.request_digest is None
        or authorization.plan_digest is None
        or authorization.authorization_digest is None
        or authorization.expires_epoch is None
        or not isinstance(replay_store, ReplayStore)
    ):
        return PublicationResult("failure", "AUTHORIZATION_INVALID", None, None)
    try:
        plan = _plan(authorization.plan)
        request_digest = _digest(authorization.request_digest)
        plan_digest = _digest(authorization.plan_digest)
        authorization_digest = _digest(authorization.authorization_digest)
        expires_epoch = _epoch(authorization.expires_epoch)
        if _plan_digest(plan) != plan_digest:
            return PublicationResult("failure", "AUTHORIZATION_INVALID", None, None)
        if (
            _authorization_digest(
                plan.dispatch_id,
                plan_digest,
                request_digest,
                expires_epoch,
            )
            != authorization_digest
        ):
            return PublicationResult("failure", "AUTHORIZATION_INVALID", None, None)
    except (AttributeError, TypeError, ValueError, UnicodeError):
        return PublicationResult("failure", "AUTHORIZATION_INVALID", None, None)
    if int(completed.timestamp()) > expires_epoch:
        _fail_reservation(
            replay_store,
            plan.dispatch_id,
            request_digest,
            "AUTHORIZATION_EXPIRED",
            int(completed.timestamp()),
        )
        return PublicationResult("failure", "AUTHORIZATION_EXPIRED", None, None)
    try:
        receipt_payload, number = _receipt(receipt, plan)
        receipt_digest = sha256_hex(canonical_json_bytes(receipt_payload))
        replay_store.complete(
            plan.dispatch_id,
            request_digest,
            receipt_digest,
            completed_epoch=int(completed.timestamp()),
        )
        return PublicationResult("success", None, receipt_digest, number)
    except (AttributeError, TypeError, ValueError, UnicodeError, sqlite3.Error):
        _fail_reservation(
            replay_store,
            plan.dispatch_id,
            request_digest,
            "PUBLICATION_RECEIPT_INVALID",
            int(completed.timestamp()),
        )
        return PublicationResult("failure", "PUBLICATION_RECEIPT_INVALID", None, None)


def _plan(value: object) -> CandidateWritePlan:
    if not isinstance(value, CandidateWritePlan) or value.status != "ready" or value.reason_code is not None:
        raise ValueError("plan")
    _dispatch_id(value.dispatch_id)
    _timestamp(value.dispatch_timestamp)
    _actor(value.trigger_actor)
    upstream = _identity(value.upstream_repository_identity)
    bot_fork = _identity(value.bot_fork_repository_identity)
    if upstream == bot_fork:
        raise ValueError("plan repositories")
    _branch(value.target_base_branch)
    if type(value.source_pull_number) is not int or value.source_pull_number <= 0:
        raise ValueError("plan pull number")
    source_base_sha = _oid(value.source_base_sha)
    source_head_sha = _oid(value.source_head_sha)
    candidate_digest = _digest(value.candidate_digest)
    for digest in (
        value.verification_report_digest,
        value.evidence_manifest_digest,
        value.intent_digest,
        value.policy_digest,
        value.patch_sha256,
    ):
        _digest(digest)
    _revision(value.base)
    left = _revision(value.left)
    right = _revision(value.right)
    parent_commit = _oid(value.parent_commit)
    _oid(value.expected_result_tree)
    branch = _branch(value.draft_branch)
    title = _text(value.draft_pr_title, 256)
    if source_head_sha != left.commit or parent_commit != source_head_sha:
        raise ValueError("plan source head")
    if source_base_sha != right.commit:
        raise ValueError("plan source base")
    if branch.split("/")[-1] != candidate_digest[:12]:
        raise ValueError("plan candidate branch")
    if title != f"AI Merge candidate {candidate_digest[:12]}":
        raise ValueError("plan title")
    return value


def _policy(value: object, plan: CandidateWritePlan) -> PublisherPolicy:
    if not isinstance(value, PublisherPolicy):
        raise ValueError("policy")
    for field in (
        value.expected_issuer,
        value.expected_audience,
        value.expected_subject,
        value.expected_workflow_ref,
    ):
        _text(field, 512)
    _identity(value.expected_repository_identity)
    _oid(value.expected_workflow_sha)
    if _identity(value.expected_upstream_repository_identity) != plan.upstream_repository_identity:
        raise ValueError("upstream policy")
    if _identity(value.expected_bot_fork_repository_identity) != plan.bot_fork_repository_identity:
        raise ValueError("fork policy")
    if _text(value.expected_base_branch, 255) != plan.target_base_branch:
        raise ValueError("base policy")
    branch_prefix = _branch_prefix(value.expected_candidate_branch_prefix)
    if plan.draft_branch != f"{branch_prefix}/{plan.candidate_digest[:12]}":
        raise ValueError("candidate branch policy")
    if not isinstance(value.allowed_actor_ids, frozenset) or not value.allowed_actor_ids:
        raise ValueError("actor ids")
    if any(type(actor_id) is not int or actor_id <= 0 for actor_id in value.allowed_actor_ids):
        raise ValueError("actor ids")
    if type(value.max_dispatch_age_seconds) is not int or not 1 <= value.max_dispatch_age_seconds <= 3600:
        raise ValueError("dispatch age")
    if type(value.clock_skew_seconds) is not int or not 0 <= value.clock_skew_seconds <= 300:
        raise ValueError("clock skew")
    return value


def _identity_projection(
    value: object,
    policy: PublisherPolicy,
    plan: CandidateWritePlan,
) -> tuple[TrustedIdentityProjection, datetime, datetime]:
    if not isinstance(value, TrustedIdentityProjection):
        raise ValueError("identity")
    exact_pairs = (
        (value.issuer, policy.expected_issuer),
        (value.audience, policy.expected_audience),
        (value.subject, policy.expected_subject),
        (value.repository_identity, policy.expected_repository_identity),
        (value.workflow_ref, policy.expected_workflow_ref),
        (value.workflow_sha, policy.expected_workflow_sha),
        (value.actor, plan.trigger_actor),
    )
    if any(actual != expected for actual, expected in exact_pairs):
        raise ValueError("identity binding")
    _identity(value.repository_identity)
    _oid(value.workflow_sha)
    if type(value.actor_id) is not int or value.actor_id not in policy.allowed_actor_ids:
        raise ValueError("actor id")
    if not isinstance(value.run_id, str) or _RUN_ID_RE.fullmatch(value.run_id) is None:
        raise ValueError("run id")
    if type(value.run_attempt) is not int or value.run_attempt <= 0:
        raise ValueError("run attempt")
    issued = _timestamp(value.issued_at)
    expires = _timestamp(value.expires_at)
    if expires <= issued:
        raise ValueError("identity time")
    return value, issued, expires


def _remote_state(value: object, plan: CandidateWritePlan) -> RemotePublicationState:
    if not isinstance(value, RemotePublicationState):
        raise ValueError("remote state")
    _identity(value.upstream_repository_identity)
    _branch(value.base_branch)
    _oid(value.base_sha)
    if type(value.source_pull_number) is not int or value.source_pull_number <= 0:
        raise ValueError("remote pull number")
    _oid(value.source_head_sha)
    _identity(value.bot_fork_repository_identity)
    _branch(value.draft_branch)
    expected = (
        (value.upstream_repository_identity, plan.upstream_repository_identity),
        (value.base_branch, plan.target_base_branch),
        (value.base_sha, plan.source_base_sha),
        (value.source_pull_number, plan.source_pull_number),
        (value.source_head_sha, plan.source_head_sha),
        (value.bot_fork_repository_identity, plan.bot_fork_repository_identity),
        (value.draft_branch, plan.draft_branch),
    )
    if any(actual != wanted for actual, wanted in expected):
        raise ValueError("remote binding")
    if value.draft_branch_exists is not False or value.draft_pr_exists is not False:
        raise ValueError("destination is not empty")
    return value


def _request_digest(
    plan_digest: str,
    identity: TrustedIdentityProjection,
    policy: PublisherPolicy,
    remote: RemotePublicationState,
) -> str:
    return sha256_hex(
        canonical_json_bytes(
            {
                "schema_version": "v1",
                "plan_digest": plan_digest,
                "identity": {
                    "issuer": identity.issuer,
                    "audience": identity.audience,
                    "subject": identity.subject,
                    "repository_identity": identity.repository_identity,
                    "workflow_ref": identity.workflow_ref,
                    "workflow_sha": identity.workflow_sha,
                    "actor": identity.actor,
                    "actor_id": identity.actor_id,
                    "run_id": identity.run_id,
                    "run_attempt": identity.run_attempt,
                    "issued_at": identity.issued_at,
                    "expires_at": identity.expires_at,
                },
                "publisher_policy": {
                    "expected_issuer": policy.expected_issuer,
                    "expected_audience": policy.expected_audience,
                    "expected_subject": policy.expected_subject,
                    "expected_repository_identity": policy.expected_repository_identity,
                    "expected_workflow_ref": policy.expected_workflow_ref,
                    "expected_workflow_sha": policy.expected_workflow_sha,
                    "allowed_actor_ids": sorted(policy.allowed_actor_ids),
                    "expected_upstream_repository_identity": policy.expected_upstream_repository_identity,
                    "expected_bot_fork_repository_identity": policy.expected_bot_fork_repository_identity,
                    "expected_base_branch": policy.expected_base_branch,
                    "expected_candidate_branch_prefix": policy.expected_candidate_branch_prefix,
                    "max_dispatch_age_seconds": policy.max_dispatch_age_seconds,
                    "clock_skew_seconds": policy.clock_skew_seconds,
                },
                "remote_state": {
                    "upstream_repository_identity": remote.upstream_repository_identity,
                    "base_branch": remote.base_branch,
                    "base_sha": remote.base_sha,
                    "source_pull_number": remote.source_pull_number,
                    "source_head_sha": remote.source_head_sha,
                    "bot_fork_repository_identity": remote.bot_fork_repository_identity,
                    "draft_branch": remote.draft_branch,
                    "draft_branch_exists": remote.draft_branch_exists,
                    "draft_pr_exists": remote.draft_pr_exists,
                },
            }
        )
    )


def _receipt(value: object, plan: CandidateWritePlan) -> tuple[dict[str, object], int]:
    if not isinstance(value, PublicationReceipt):
        raise ValueError("receipt")
    upstream = _identity(value.upstream_repository_identity)
    bot_fork = _identity(value.bot_fork_repository_identity)
    base_branch = _branch(value.target_base_branch)
    draft_branch = _branch(value.draft_branch)
    parent_commit = _oid(value.parent_commit)
    published_commit = _oid(value.published_commit)
    branch_head_sha = _oid(value.branch_head_sha)
    pr_head_sha = _oid(value.pr_head_sha)
    pr_base_sha = _oid(value.pr_base_sha)
    observed_result_tree = _oid(value.observed_result_tree)
    title = _text(value.draft_pr_title, 256)
    expected = (
        (upstream, plan.upstream_repository_identity),
        (bot_fork, plan.bot_fork_repository_identity),
        (base_branch, plan.target_base_branch),
        (draft_branch, plan.draft_branch),
        (parent_commit, plan.parent_commit),
        (branch_head_sha, published_commit),
        (pr_head_sha, published_commit),
        (pr_base_sha, plan.source_base_sha),
        (observed_result_tree, plan.expected_result_tree),
        (title, plan.draft_pr_title),
    )
    if any(actual != wanted for actual, wanted in expected):
        raise ValueError("receipt binding")
    if value.is_draft is not True:
        raise ValueError("PR must be draft")
    if type(value.draft_pr_number) is not int or value.draft_pr_number <= 0:
        raise ValueError("PR number")
    return (
        {
            "schema_version": "v1",
            "upstream_repository_identity": value.upstream_repository_identity,
            "bot_fork_repository_identity": value.bot_fork_repository_identity,
            "target_base_branch": value.target_base_branch,
            "draft_branch": value.draft_branch,
            "parent_commit": value.parent_commit,
            "published_commit": value.published_commit,
            "branch_head_sha": value.branch_head_sha,
            "pr_head_sha": value.pr_head_sha,
            "pr_base_sha": value.pr_base_sha,
            "observed_result_tree": value.observed_result_tree,
            "draft_pr_number": value.draft_pr_number,
            "draft_pr_title": value.draft_pr_title,
            "is_draft": value.is_draft,
        },
        value.draft_pr_number,
    )


def _timestamp(value: object) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z") or len(value.encode("utf-8")) > 64:
        raise ValueError("timestamp")
    parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp")
    return parsed.astimezone(timezone.utc)


def _text(value: object, limit: int) -> str:
    if not isinstance(value, str) or not value or len(value.encode("utf-8")) > limit:
        raise ValueError("text")
    return value


def _branch(value: object) -> str:
    text = _text(value, 255)
    if _BRANCH_RE.fullmatch(text) is None or ".." in text:
        raise ValueError("branch")
    if any(part in {"", ".", ".."} for part in text.split("/")):
        raise ValueError("branch")
    return text


def _branch_prefix(value: object) -> str:
    return _branch(value)


def _actor(value: object) -> str:
    if not isinstance(value, str) or _ACTOR_RE.fullmatch(value) is None:
        raise ValueError("actor")
    return value


def _dispatch_id(value: object) -> str:
    if not isinstance(value, str) or _DISPATCH_ID_RE.fullmatch(value) is None:
        raise ValueError("dispatch id")
    return value


def _identity(value: object) -> str:
    text = _text(value, 256)
    if _IDENTITY_RE.fullmatch(text) is None:
        raise ValueError("identity")
    return text


def _oid(value: object) -> str:
    if not isinstance(value, str) or _OID_RE.fullmatch(value) is None:
        raise ValueError("oid")
    return value


def _digest(value: object) -> str:
    if not isinstance(value, str) or _DIGEST_RE.fullmatch(value) is None:
        raise ValueError("digest")
    return value


def _epoch(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("epoch")
    return value


def _revision(value: object) -> Revision:
    if not isinstance(value, Revision):
        raise ValueError("revision")
    _oid(value.commit)
    _oid(value.tree)
    return value


def _revision_payload(value: Revision) -> dict[str, str]:
    return {"commit": value.commit, "tree": value.tree}


def _plan_digest(plan: CandidateWritePlan) -> str:
    assert plan.base is not None and plan.left is not None and plan.right is not None
    return sha256_hex(
        canonical_json_bytes(
            {
                "schema_version": "v1",
                "status": plan.status,
                "reason_code": plan.reason_code,
                "dispatch_id": plan.dispatch_id,
                "dispatch_timestamp": plan.dispatch_timestamp,
                "trigger_actor": plan.trigger_actor,
                "upstream_repository_identity": plan.upstream_repository_identity,
                "bot_fork_repository_identity": plan.bot_fork_repository_identity,
                "target_base_branch": plan.target_base_branch,
                "source_pull_number": plan.source_pull_number,
                "source_base_sha": plan.source_base_sha,
                "source_head_sha": plan.source_head_sha,
                "candidate_digest": plan.candidate_digest,
                "verification_report_digest": plan.verification_report_digest,
                "evidence_manifest_digest": plan.evidence_manifest_digest,
                "intent_digest": plan.intent_digest,
                "policy_digest": plan.policy_digest,
                "patch_sha256": plan.patch_sha256,
                "base": _revision_payload(plan.base),
                "left": _revision_payload(plan.left),
                "right": _revision_payload(plan.right),
                "parent_commit": plan.parent_commit,
                "expected_result_tree": plan.expected_result_tree,
                "draft_branch": plan.draft_branch,
                "draft_pr_title": plan.draft_pr_title,
            }
        )
    )


def _authorization_digest(
    dispatch_id: object,
    plan_digest: object,
    request_digest: object,
    expires_epoch: object,
) -> str:
    return sha256_hex(
        canonical_json_bytes(
            {
                "schema_version": "v1",
                "dispatch_id": _dispatch_id(dispatch_id),
                "plan_digest": _digest(plan_digest),
                "request_digest": _digest(request_digest),
                "expires_epoch": _epoch(expires_epoch),
                "write_authority": "draft-bot-fork-only",
            }
        )
    )


def _fail_reservation(
    replay_store: ReplayStore,
    dispatch_id: object,
    request_digest: object,
    reason_code: str,
    terminal_epoch: int,
) -> None:
    try:
        replay_store.fail(
            dispatch_id,
            request_digest,
            sha256_hex(reason_code.encode("ascii")),
            failed_epoch=terminal_epoch,
        )
    except (TypeError, ValueError, sqlite3.Error):
        pass


def _abstain(reason_code: str) -> PublicationAuthorization:
    return PublicationAuthorization("abstain", reason_code, None, None, None, None, None)


__all__ = [
    "PublicationAuthorization",
    "PublicationAuthorizationRequest",
    "PublicationReceipt",
    "PublicationResult",
    "PublisherPolicy",
    "RemotePublicationState",
    "TrustedIdentityProjection",
    "authorize_candidate_publication",
    "finalize_candidate_publication",
]
