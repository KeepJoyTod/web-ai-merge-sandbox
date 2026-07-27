"""Fail-closed binding for PR and merge-queue final SHA verification.

The module consumes bounded projections only.  It neither calls GitHub nor
executes repository code and it never treats a PR-head receipt as evidence for
a later merge-group SHA.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re


_IDENTITY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,254}$")
_OID_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
_PR_ACTIONS = frozenset({"opened", "reopened", "synchronize", "ready_for_review"})


@dataclass(frozen=True)
class FinalShaVerification:
    subject_sha: object
    base_sha: object
    check_name: object
    trusted_producer: object
    report_digest: object
    conclusion: object


@dataclass(frozen=True)
class FinalShaGateRequest:
    event_payload: object
    verification: object
    expected_repository_identity: object
    expected_base_ref: object
    expected_check_name: object
    expected_trusted_producer: object


@dataclass(frozen=True)
class FinalShaGateDecision:
    status: str
    reason_code: str | None
    stage: str | None
    repository_identity: str | None
    base_ref: str | None
    base_sha: str | None
    final_sha: str | None
    source_pull_number: int | None
    report_digest: str | None


def evaluate_final_sha_gate(request: object) -> FinalShaGateDecision:
    try:
        if not isinstance(request, FinalShaGateRequest):
            return _abstain("INVALID_FINAL_SHA_REQUEST")
        expected_repository = _identity(request.expected_repository_identity)
        expected_base_ref = _branch(request.expected_base_ref)
        expected_check = _bounded_text(request.expected_check_name, 256)
        expected_producer = _bounded_text(request.expected_trusted_producer, 256)
        stage, repository, base_ref, base_sha, final_sha, pull_number = _event(
            request.event_payload
        )
        if repository != expected_repository:
            return _abstain("EVENT_REPOSITORY_MISMATCH")
        if base_ref != expected_base_ref:
            return _abstain("EVENT_BASE_REF_MISMATCH")
        verification = request.verification
        if not isinstance(verification, FinalShaVerification):
            return _abstain("VERIFICATION_INVALID")
        if verification.conclusion != "success":
            return _abstain("VERIFICATION_NOT_SUCCESS")
        if _bounded_text(verification.check_name, 256) != expected_check:
            return _abstain("CHECK_NAME_MISMATCH")
        if _bounded_text(verification.trusted_producer, 256) != expected_producer:
            return _abstain("PRODUCER_MISMATCH")
        if _oid(verification.base_sha) != base_sha:
            return _abstain("BASE_SHA_MISMATCH")
        if _oid(verification.subject_sha) != final_sha:
            return _abstain("FINAL_SHA_MISMATCH")
        report_digest = _digest(verification.report_digest)
        return FinalShaGateDecision(
            status="ready",
            reason_code=None,
            stage=stage,
            repository_identity=repository,
            base_ref=base_ref,
            base_sha=base_sha,
            final_sha=final_sha,
            source_pull_number=pull_number,
            report_digest=report_digest,
        )
    except (AttributeError, TypeError, ValueError, UnicodeError):
        return _abstain("INVALID_FINAL_SHA_REQUEST")


def _event(value: object) -> tuple[str, str, str, str, str, int | None]:
    payload = _mapping(value)
    event_name = payload.get("event_name")
    action = payload.get("action")
    repository = _identity(_mapping(payload.get("repository")).get("full_name"))
    if event_name == "pull_request_target":
        if action not in _PR_ACTIONS:
            raise ValueError("pull request action")
        pull_request = _mapping(payload.get("pull_request"))
        number = pull_request.get("number")
        if type(number) is not int or number <= 0:
            raise ValueError("pull request number")
        base = _mapping(pull_request.get("base"))
        head = _mapping(pull_request.get("head"))
        return (
            "pull_request",
            repository,
            _branch(base.get("ref")),
            _oid(base.get("sha")),
            _oid(head.get("sha")),
            number,
        )
    if event_name == "merge_group":
        if action != "checks_requested":
            raise ValueError("merge group action")
        merge_group = _mapping(payload.get("merge_group"))
        base_ref = _bounded_text(merge_group.get("base_ref"), 300)
        if not base_ref.startswith("refs/heads/"):
            raise ValueError("merge group base ref")
        head_ref = _bounded_text(merge_group.get("head_ref"), 300)
        if not head_ref.startswith("refs/heads/gh-readonly-queue/"):
            raise ValueError("merge group head ref")
        return (
            "merge_group",
            repository,
            _branch(base_ref.removeprefix("refs/heads/")),
            _oid(merge_group.get("base_sha")),
            _oid(merge_group.get("head_sha")),
            None,
        )
    raise ValueError("event name")


def _mapping(value: object) -> Mapping[object, object]:
    if not isinstance(value, Mapping):
        raise ValueError("mapping")
    return value


def _bounded_text(value: object, limit: int) -> str:
    if not isinstance(value, str) or not value or len(value.encode("utf-8")) > limit:
        raise ValueError("text")
    return value


def _identity(value: object) -> str:
    text = _bounded_text(value, 256)
    if _IDENTITY_RE.fullmatch(text) is None:
        raise ValueError("identity")
    return text


def _branch(value: object) -> str:
    text = _bounded_text(value, 255)
    if _BRANCH_RE.fullmatch(text) is None or ".." in text:
        raise ValueError("branch")
    return text


def _oid(value: object) -> str:
    if not isinstance(value, str) or _OID_RE.fullmatch(value) is None:
        raise ValueError("oid")
    return value


def _digest(value: object) -> str:
    if not isinstance(value, str) or _DIGEST_RE.fullmatch(value) is None:
        raise ValueError("digest")
    return value


def _abstain(reason_code: str) -> FinalShaGateDecision:
    return FinalShaGateDecision(
        status="abstain",
        reason_code=reason_code,
        stage=None,
        repository_identity=None,
        base_ref=None,
        base_sha=None,
        final_sha=None,
        source_pull_number=None,
        report_digest=None,
    )


__all__ = [
    "FinalShaGateDecision",
    "FinalShaGateRequest",
    "FinalShaVerification",
    "evaluate_final_sha_gate",
]
