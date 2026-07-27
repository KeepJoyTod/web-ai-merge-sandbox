"""Immutable, fail-closed summaries for one AI merge verification run.

This module is a pure contract boundary.  File collection, JUnit/SARIF parsing,
tool execution and report publishing belong to trusted adapters outside it.
Only bounded digests and normalized counters cross into the report.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re

from ai_merge_platform.contracts import CandidateRecord, Revision, canonical_json_bytes, sha256_hex

from .contracts import CandidateVerificationReport, CheckResult, VerificationContext


_SCHEMA_VERSION = "v1"
_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
_OID_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
_REASON_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$")
_ARTIFACT_KINDS = frozenset({"junit", "sarif"})
_SEVERITIES = ("none", "low", "medium", "high", "critical")
_MAX_TOOL_VERSIONS = 32
_MAX_CHECKS = 64
_MAX_ARTIFACTS = 8


class VerificationReportError(ValueError):
    """Raised when a report input is malformed or has an invalid binding."""


@dataclass(frozen=True)
class CheckReceipt:
    """Bounded, raw-log-free receipt for one policy-frozen check."""

    check_id: str
    status: str
    reason_code: str | None
    duration_ms: int
    output_digest: str
    output_bytes: int


@dataclass(frozen=True)
class ArtifactSummary:
    """A digest and normalized outcome counters, never an artifact payload."""

    kind: str
    digest: str
    size_bytes: int
    sarif_highest_severity: str
    junit_tests: int
    junit_failures: int
    junit_errors: int
    junit_skipped: int


@dataclass(frozen=True)
class VerificationReport:
    """Canonical report that cannot be successful with any missing gate."""

    schema_version: str
    repository_identity: str
    candidate_digest: str
    base: Revision
    left: Revision
    right: Revision
    evidence_manifest_digest: str
    evidence_artifact_digest: str
    intent_digest: str
    policy_digest: str
    patch_sha256: str
    claimed_result_tree: str | None
    observed_result_tree: str
    runner_profile_digest: str
    trusted_producer: str
    tool_versions: tuple[tuple[str, str], ...]
    check_receipts: tuple[CheckReceipt, ...]
    artifacts: tuple[ArtifactSummary, ...]
    status: str
    reason_code: str | None

    def as_dict(self) -> dict[str, object]:
        """Return the canonical, raw-data-free report projection."""

        _validate_report(self)
        return {
            "schema_version": self.schema_version,
            "repository_identity": self.repository_identity,
            "candidate_digest": self.candidate_digest,
            "base": _revision_dict(self.base),
            "left": _revision_dict(self.left),
            "right": _revision_dict(self.right),
            "evidence_manifest_digest": self.evidence_manifest_digest,
            "evidence_artifact_digest": self.evidence_artifact_digest,
            "intent_digest": self.intent_digest,
            "policy_digest": self.policy_digest,
            "patch_sha256": self.patch_sha256,
            "claimed_result_tree": self.claimed_result_tree,
            "observed_result_tree": self.observed_result_tree,
            "runner_profile_digest": self.runner_profile_digest,
            "trusted_producer": self.trusted_producer,
            "tool_versions": {key: value for key, value in self.tool_versions},
            "check_receipts": [_receipt_dict(receipt) for receipt in self.check_receipts],
            "artifacts": [_artifact_dict(summary) for summary in self.artifacts],
            "status": self.status,
            "reason_code": self.reason_code,
        }

    @property
    def digest(self) -> str:
        """Return the digest used by a future trusted publishing adapter."""

        return sha256_hex(canonical_json_bytes(self.as_dict()))


def build_verification_report(
    context: object,
    verification: object,
    *,
    repository_identity: object,
    evidence_artifact_digest: object,
    runner_profile_digest: object,
    tool_versions: object,
    check_receipts: object,
    artifacts: object,
    required_artifact_kinds: object,
) -> VerificationReport:
    """Bind trusted verification facts into a deterministic failure-closed report."""

    if not isinstance(context, VerificationContext):
        raise VerificationReportError("context must be a VerificationContext")
    if not isinstance(verification, CandidateVerificationReport):
        raise VerificationReportError("verification must be a CandidateVerificationReport")
    candidate = context.candidate
    _validate_candidate(candidate)
    identity = _bounded_text(repository_identity, "repository_identity", 256)
    artifact_digest = _digest(evidence_artifact_digest, "evidence_artifact_digest")
    profile_digest = _digest(runner_profile_digest, "runner_profile_digest")
    versions = _tool_versions(tool_versions)
    required_kinds = _required_kinds(required_artifact_kinds)
    receipts = _receipts(check_receipts)
    summaries = _artifacts(artifacts)
    _validate_binding(
        context,
        verification,
        artifact_digest,
        receipts,
        summaries,
        required_kinds,
    )

    status, reason = _outcome(verification, receipts, summaries, required_kinds)
    report = VerificationReport(
        schema_version=_SCHEMA_VERSION,
        repository_identity=identity,
        candidate_digest=_candidate_digest(candidate),
        base=candidate.base,
        left=candidate.left,
        right=candidate.right,
        evidence_manifest_digest=candidate.evidence_manifest_digest,
        evidence_artifact_digest=artifact_digest,
        intent_digest=candidate.intent_digest,
        policy_digest=candidate.policy_digest,
        patch_sha256=candidate.patch_sha256 or "",
        claimed_result_tree=candidate.claimed_result_tree,
        observed_result_tree=verification.observed_result_tree or "",
        runner_profile_digest=profile_digest,
        trusted_producer=context.trusted_producer,
        tool_versions=versions,
        check_receipts=receipts,
        artifacts=summaries,
        status=status,
        reason_code=reason,
    )
    _validate_report(report)
    return report


def _validate_binding(
    context: VerificationContext,
    verification: CandidateVerificationReport,
    evidence_artifact_digest: str,
    receipts: tuple[CheckReceipt, ...],
    artifacts: tuple[ArtifactSummary, ...],
    required_kinds: tuple[str, ...],
) -> None:
    candidate = context.candidate
    if candidate.left.tree != context.left_tree:
        raise VerificationReportError("candidate left tree does not match context")
    if evidence_artifact_digest != candidate.evidence_manifest_digest:
        raise VerificationReportError("evidence artifact digest does not match candidate")
    if verification.trusted_producer != context.trusted_producer:
        raise VerificationReportError("verification producer does not match context")
    if verification.claimed_result_tree != candidate.claimed_result_tree:
        raise VerificationReportError("claimed result tree does not match candidate")
    if verification.observed_result_tree is None:
        raise VerificationReportError("observed result tree is missing")
    if not _oid(verification.observed_result_tree):
        raise VerificationReportError("observed result tree is malformed")
    expected_check_ids = tuple(check.name for check in context.required_checks)
    if not expected_check_ids or len(set(expected_check_ids)) != len(expected_check_ids):
        raise VerificationReportError("context required checks are malformed")
    if tuple(receipt.check_id for receipt in receipts) != expected_check_ids:
        raise VerificationReportError("check receipts do not exactly match required checks")
    if len(verification.check_results) != len(expected_check_ids) or any(
        not isinstance(result, CheckResult) for result in verification.check_results
    ):
        raise VerificationReportError("verification check results do not match required checks")
    if tuple(summary.kind for summary in artifacts) != required_kinds:
        raise VerificationReportError("artifact summaries do not exactly match required artifact kinds")


def _outcome(
    verification: CandidateVerificationReport,
    receipts: tuple[CheckReceipt, ...],
    artifacts: tuple[ArtifactSummary, ...],
    required_kinds: tuple[str, ...],
) -> tuple[str, str | None]:
    if verification.status != "success" or verification.reason_code is not None:
        return "failure", "VERIFICATION_NOT_SUCCESS"
    if not _oid(verification.observed_result_tree):
        return "failure", "OBSERVED_RESULT_TREE_MISSING"
    if verification.claimed_result_tree is None:
        return "failure", "CLAIMED_TREE_MISSING"
    if verification.claimed_result_tree != verification.observed_result_tree:
        return "failure", "CLAIMED_TREE_MISMATCH"
    if any(result.status != "success" or result.reason_code is not None for result in verification.check_results):
        return "failure", "CHECK_RESULT_NOT_SUCCESS"
    if any(receipt.status != "success" or receipt.reason_code is not None for receipt in receipts):
        return "failure", "CHECK_RECEIPT_NOT_SUCCESS"
    if set(required_kinds) != set(summary.kind for summary in artifacts):
        return "failure", "REQUIRED_ARTIFACT_MISSING"
    for summary in artifacts:
        if summary.kind == "sarif" and summary.sarif_highest_severity in {"high", "critical"}:
            return "failure", "SARIF_HIGH_SEVERITY"
        if summary.kind == "junit" and (
            summary.junit_failures or summary.junit_errors or summary.junit_skipped
        ):
            return "failure", "JUNIT_NOT_CLEAN"
    return "success", None


def _validate_candidate(candidate: object) -> None:
    if not isinstance(candidate, CandidateRecord) or candidate.decision != "candidate":
        raise VerificationReportError("candidate must be a candidate record")
    if candidate.preimage_tree != candidate.left.tree or not all(
        _oid(value) for value in (candidate.base.commit, candidate.base.tree, candidate.left.commit,
                                  candidate.left.tree, candidate.right.commit, candidate.right.tree,
                                  candidate.preimage_tree)
    ):
        raise VerificationReportError("candidate revisions are malformed")
    for value, label in (
        (candidate.evidence_manifest_digest, "evidence_manifest_digest"),
        (candidate.intent_digest, "intent_digest"),
        (candidate.policy_digest, "policy_digest"),
        (candidate.patch_sha256, "patch_sha256"),
    ):
        _digest(value, label)
    if candidate.claimed_result_tree is not None and not _oid(candidate.claimed_result_tree):
        raise VerificationReportError("candidate claimed result tree is malformed")


def _candidate_digest(candidate: CandidateRecord) -> str:
    return sha256_hex(canonical_json_bytes({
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
    }))


def _tool_versions(value: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, Mapping) or not value or len(value) > _MAX_TOOL_VERSIONS:
        raise VerificationReportError("tool_versions must be a bounded non-empty mapping")
    items: list[tuple[str, str]] = []
    for key, version in value.items():
        name = _identifier(key, "tool version key")
        text = _bounded_text(version, "tool version", 128)
        items.append((name, text))
    if len({key for key, _ in items}) != len(items):
        raise VerificationReportError("tool_versions contains duplicate keys")
    return tuple(sorted(items))


def _receipts(value: object) -> tuple[CheckReceipt, ...]:
    if not isinstance(value, tuple) or not value or len(value) > _MAX_CHECKS:
        raise VerificationReportError("check_receipts must be a bounded non-empty tuple")
    receipts: list[CheckReceipt] = []
    for receipt in value:
        if not isinstance(receipt, CheckReceipt):
            raise VerificationReportError("check receipt has an invalid type")
        _identifier(receipt.check_id, "check_id")
        if receipt.status not in {"success", "failure", "skipped"}:
            raise VerificationReportError("check receipt has an invalid status")
        if receipt.status == "success" and receipt.reason_code is not None:
            raise VerificationReportError("successful check receipt has a reason code")
        if receipt.status != "success" and not _identifier(receipt.reason_code, "reason_code"):
            raise VerificationReportError("failed or skipped check receipt lacks a reason code")
        if type(receipt.duration_ms) is not int or not 0 <= receipt.duration_ms <= 3_600_000:
            raise VerificationReportError("check receipt duration is out of bounds")
        _digest(receipt.output_digest, "check receipt output_digest")
        if type(receipt.output_bytes) is not int or not 0 <= receipt.output_bytes <= 16 * 1024 * 1024:
            raise VerificationReportError("check receipt output size is out of bounds")
        receipts.append(receipt)
    if len({receipt.check_id for receipt in receipts}) != len(receipts):
        raise VerificationReportError("check receipts contain duplicate ids")
    return tuple(receipts)


def _artifacts(value: object) -> tuple[ArtifactSummary, ...]:
    if not isinstance(value, tuple) or len(value) > _MAX_ARTIFACTS:
        raise VerificationReportError("artifacts must be a bounded tuple")
    summaries: list[ArtifactSummary] = []
    for summary in value:
        if not isinstance(summary, ArtifactSummary) or summary.kind not in _ARTIFACT_KINDS:
            raise VerificationReportError("artifact summary has an invalid kind")
        _digest(summary.digest, "artifact digest")
        if type(summary.size_bytes) is not int or not 0 < summary.size_bytes <= 64 * 1024 * 1024:
            raise VerificationReportError("artifact size is out of bounds")
        if summary.sarif_highest_severity not in _SEVERITIES:
            raise VerificationReportError("artifact SARIF severity is invalid")
        counters = (summary.junit_tests, summary.junit_failures, summary.junit_errors, summary.junit_skipped)
        if any(type(counter) is not int or counter < 0 for counter in counters):
            raise VerificationReportError("artifact JUnit counters are invalid")
        if summary.junit_failures + summary.junit_errors + summary.junit_skipped > summary.junit_tests:
            raise VerificationReportError("artifact JUnit counters are inconsistent")
        if summary.kind == "junit" and summary.sarif_highest_severity != "none":
            raise VerificationReportError("JUnit summary cannot carry SARIF severity")
        if summary.kind == "sarif" and any(counters):
            raise VerificationReportError("SARIF summary cannot carry JUnit counters")
        summaries.append(summary)
    if len({summary.kind for summary in summaries}) != len(summaries):
        raise VerificationReportError("artifact summaries contain duplicate kinds")
    return tuple(sorted(summaries, key=lambda summary: summary.kind))


def _required_kinds(value: object) -> tuple[str, ...]:
    if not isinstance(value, tuple) or len(value) > len(_ARTIFACT_KINDS):
        raise VerificationReportError("required_artifact_kinds must be a bounded tuple")
    if any(kind not in _ARTIFACT_KINDS for kind in value) or len(set(value)) != len(value):
        raise VerificationReportError("required_artifact_kinds is invalid")
    return tuple(sorted(value))


def _validate_report(report: VerificationReport) -> None:
    if report.schema_version != _SCHEMA_VERSION or report.status not in {"success", "failure"}:
        raise VerificationReportError("report schema or status is invalid")
    _bounded_text(report.repository_identity, "repository_identity", 256)
    for value, label in (
        (report.candidate_digest, "candidate_digest"),
        (report.evidence_manifest_digest, "evidence_manifest_digest"),
        (report.evidence_artifact_digest, "evidence_artifact_digest"),
        (report.intent_digest, "intent_digest"),
        (report.policy_digest, "policy_digest"),
        (report.patch_sha256, "patch_sha256"),
        (report.runner_profile_digest, "runner_profile_digest"),
    ):
        _digest(value, label)
    for revision in (report.base, report.left, report.right):
        if not isinstance(revision, Revision) or not _oid(revision.commit) or not _oid(revision.tree):
            raise VerificationReportError("report revision is invalid")
    if report.claimed_result_tree is not None and not _oid(report.claimed_result_tree):
        raise VerificationReportError("report claimed result tree is invalid")
    if not _oid(report.observed_result_tree):
        raise VerificationReportError("report observed result tree is invalid")
    _bounded_text(report.trusted_producer, "trusted_producer", 256)
    _tool_versions(dict(report.tool_versions))
    _receipts(report.check_receipts)
    _artifacts(report.artifacts)
    if report.status == "success" and report.reason_code is not None:
        raise VerificationReportError("successful report has a reason code")
    if report.status == "failure" and not _reason_code(report.reason_code, "reason_code"):
        raise VerificationReportError("failed report lacks a reason code")


def _digest(value: object, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise VerificationReportError(f"{label} must be a SHA-256 digest")
    return value


def _oid(value: object) -> bool:
    return isinstance(value, str) and _OID_RE.fullmatch(value) is not None


def _identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or _ID_RE.fullmatch(value) is None:
        raise VerificationReportError(f"{label} must be a bounded lowercase identifier")
    return value


def _reason_code(value: object, label: str) -> str:
    if not isinstance(value, str) or _REASON_CODE_RE.fullmatch(value) is None:
        raise VerificationReportError(f"{label} must be a bounded uppercase reason code")
    return value


def _bounded_text(value: object, label: str, maximum: int) -> str:
    if not isinstance(value, str) or not value or value.strip() != value or len(value.encode("utf-8")) > maximum:
        raise VerificationReportError(f"{label} must be bounded non-empty text")
    return value


def _revision_dict(revision: Revision) -> dict[str, str]:
    return {"commit": revision.commit, "tree": revision.tree}


def _receipt_dict(receipt: CheckReceipt) -> dict[str, object]:
    return {
        "check_id": receipt.check_id,
        "status": receipt.status,
        "reason_code": receipt.reason_code,
        "duration_ms": receipt.duration_ms,
        "output_digest": receipt.output_digest,
        "output_bytes": receipt.output_bytes,
    }


def _artifact_dict(summary: ArtifactSummary) -> dict[str, object]:
    return {
        "kind": summary.kind,
        "digest": summary.digest,
        "size_bytes": summary.size_bytes,
        "sarif_highest_severity": summary.sarif_highest_severity,
        "junit_tests": summary.junit_tests,
        "junit_failures": summary.junit_failures,
        "junit_errors": summary.junit_errors,
        "junit_skipped": summary.junit_skipped,
    }


__all__ = [
    "ArtifactSummary",
    "CheckReceipt",
    "VerificationReport",
    "VerificationReportError",
    "build_verification_report",
]
