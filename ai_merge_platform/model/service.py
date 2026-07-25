"""Fail-closed local candidate proposal service.

The service has no network, filesystem, Git, credential, or GitHub access.
It only calls a caller-injected transport after validating its entire trusted
context, then converts every failure into a domain ``abstain`` record.
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
import re
from typing import Mapping

from ai_merge_platform.contracts import (
    CandidateRecord,
    ContractValidationError,
    EvidenceManifest,
    IntentAttestation,
    OwnerAttestation,
    Revision,
    canonical_json_bytes,
    sha256_hex,
)
from ai_merge_platform.eligibility import CandidateEligibilityDecision

from .contracts import ProposalContext
from .patch import PatchPrecheckError, precheck_unified_diff_patch
from .prompt import build_prompt
from .transport import ModelTransport


_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
_MAX_RESPONSE_BYTES = 1_048_576


def propose(
    context: ProposalContext,
    *,
    transport: ModelTransport,
    now: str | datetime,
) -> CandidateRecord:
    """Return a bound candidate or a local abstention.

    Any malformed/stale/unresolved context prevents the transport call.  Once
    called, transport, response parsing, response budget, and patch validation
    errors are also fail-closed to a record whose B/L/R and digests remain bound
    to the original trusted context.
    """

    local_failure = proposal_context_failure(context, now=now)
    if local_failure is not None:
        return _abstain(context, local_failure)

    try:
        prompt = build_prompt(context)
    except (ContractValidationError, TypeError, ValueError, UnicodeError):
        return _abstain(context, "prompt_invalid")
    if sha256_hex(prompt.encode("utf-8")) != context.prompt_digest:
        return _abstain(context, "prompt_digest_mismatch")

    try:
        response = transport.request(
            prompt=prompt,
            provider_config_fingerprint=context.provider_config_fingerprint,
        )
    except Exception:
        # A model transport is untrusted I/O.  No provider exception escapes the
        # proposal boundary and no exception type grants a permissive fallback.
        return _abstain(context, "transport_failure")

    try:
        response_bytes = _response_bytes(response)
        if len(response_bytes) > context.max_model_response_bytes:
            return _abstain(context, "response_over_budget")
        payload = _strict_json_object(response)
        return _candidate_or_abstain_from_payload(context, payload)
    except (ContractValidationError, PatchPrecheckError, TypeError, ValueError, UnicodeError):
        return _abstain(context, "invalid_model_response")


def proposal_context_failure(context: object, *, now: str | datetime) -> str | None:
    if not isinstance(context, ProposalContext):
        return "invalid_context"
    if not isinstance(context.evidence_manifest, EvidenceManifest):
        return "invalid_evidence_manifest"
    if not isinstance(context.intent_attestation, IntentAttestation):
        return "invalid_intent_attestation"
    try:
        actual_manifest_digest = _evidence_manifest_digest(context.evidence_manifest)
    except (AttributeError, ContractValidationError, TypeError, ValueError, UnicodeError):
        return "invalid_evidence_manifest"
    if actual_manifest_digest != context.evidence_manifest_digest:
        return "evidence_manifest_digest_invalid"
    artifact_failure = _artifact_failure(context)
    if artifact_failure is not None:
        return artifact_failure
    if not isinstance(context.eligibility, CandidateEligibilityDecision) or not context.eligibility.eligible:
        return "candidate_ineligible"
    if context.unresolved_unknowns:
        return "unresolved_unknowns"
    if not _same_revision(context.base, context.evidence_manifest.base):
        return "base_binding_mismatch"
    if not _same_revision(context.left, context.evidence_manifest.left):
        return "left_binding_mismatch"
    if not _same_revision(context.right, context.evidence_manifest.right):
        return "right_binding_mismatch"
    if not _same_revision(context.base, context.intent_attestation.base):
        return "base_attestation_mismatch"
    if not _same_revision(context.left, context.intent_attestation.left):
        return "left_attestation_mismatch"
    if not _same_revision(context.right, context.intent_attestation.right):
        return "right_attestation_mismatch"
    if context.intent_digest != context.evidence_manifest.intent_digest:
        return "intent_binding_mismatch"
    if context.intent_digest != context.intent_attestation.intent_digest:
        return "intent_attestation_mismatch"
    if context.policy_digest != context.evidence_manifest.policy_digest:
        return "policy_binding_mismatch"
    if context.policy_digest != context.intent_attestation.policy_digest:
        return "policy_attestation_mismatch"
    if context.evidence_manifest_digest != context.trusted_evidence_manifest_digest:
        return "evidence_digest_mismatch"
    if context.evidence_artifact_digest != context.trusted_evidence_artifact_digest:
        return "artifact_digest_mismatch"
    if context.evidence_artifact_digest != context.intent_attestation.artifact_digest:
        return "artifact_attestation_mismatch"
    if context.evidence_producer_id != context.trusted_evidence_producer_id:
        return "producer_mismatch"
    if context.evidence_producer_id != context.intent_attestation.producer_id:
        return "producer_attestation_mismatch"
    if context.evidence_run_id != context.trusted_evidence_run_id:
        return "run_mismatch"
    if context.evidence_run_id != context.intent_attestation.run_id:
        return "run_attestation_mismatch"
    if (
        context.evidence_manifest.repository_identity
        != context.intent_attestation.repository_identity
    ):
        return "repository_attestation_mismatch"
    if not all(
        isinstance(value, str) and _DIGEST_RE.fullmatch(value)
        for value in (
            context.evidence_manifest_digest,
            context.trusted_evidence_manifest_digest,
            context.evidence_artifact_digest,
            context.trusted_evidence_artifact_digest,
            context.intent_digest,
            context.policy_digest,
            context.prompt_digest,
            context.provider_config_fingerprint,
        )
    ):
        return "invalid_digest"
    if not _safe_path_closure(context.path_closure):
        return "invalid_path_closure"
    approval_failure = _approval_failure(context, now=now)
    if approval_failure is not None:
        return approval_failure
    if type(context.max_model_response_bytes) is not int or not 0 < context.max_model_response_bytes <= _MAX_RESPONSE_BYTES:
        return "invalid_response_budget"
    if not _attestation_current(context, now=now):
        return "attestation_expired"
    return None


def _candidate_or_abstain_from_payload(
    context: ProposalContext, payload: Mapping[str, object]
) -> CandidateRecord:
    decision = payload.get("decision")
    if decision == "abstain":
        _require_exact_keys(payload, {"decision", "reason_code"})
        reason_code = payload["reason_code"]
        if not isinstance(reason_code, str) or not reason_code:
            raise ValueError("invalid abstain reason")
        return _abstain(context, "model_abstained")
    if decision != "candidate":
        raise ValueError("unsupported model decision")
    _require_exact_keys(payload, {"decision", "patch_format", "patch"})
    patch_format = payload["patch_format"]
    patch = payload["patch"]
    if patch_format != "unified-diff" or not isinstance(patch, str):
        raise ValueError("invalid candidate patch")
    precheck_unified_diff_patch(patch, context.path_closure)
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
            "patch_format": "unified-diff",
            "patch": patch,
            "patch_sha256": sha256_hex(patch.encode("utf-8")),
        }
    )


def _abstain(context: object, reason_code: str) -> CandidateRecord:
    """Build an abstain record without inventing a fallback identity.

    ``ProposalContext`` is an internal typed interface.  If a caller bypasses
    it entirely, fail loudly rather than fabricate B/L/R identifiers that might
    look authoritative.
    """

    if not isinstance(context, ProposalContext):
        raise TypeError("context must be a ProposalContext")
    return CandidateRecord.from_dict(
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


def _strict_json_object(response: str) -> Mapping[str, object]:
    if not isinstance(response, str):
        raise TypeError("model response must be text")

    def reject_constant(value: str) -> object:
        raise ValueError(f"non-finite JSON constant: {value}")

    def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    decoder = json.JSONDecoder(object_pairs_hook=unique_object, parse_constant=reject_constant)
    payload, end = decoder.raw_decode(response)
    if response[end:].strip():
        raise ValueError("trailing response content")
    if not isinstance(payload, dict):
        raise ValueError("model response must be a JSON object")
    return payload


def _response_bytes(response: object) -> bytes:
    if not isinstance(response, str):
        raise TypeError("model response must be text")
    return response.encode("utf-8", "strict")


def _attestation_current(context: ProposalContext, *, now: str | datetime) -> bool:
    try:
        now_value = _as_utc(now)
        issued_at = _as_utc(context.intent_attestation.issued_at)
        expires_at = _as_utc(context.intent_attestation.expires_at)
    except (TypeError, ValueError):
        return False
    return issued_at <= now_value < expires_at


def _evidence_manifest_digest(manifest: EvidenceManifest) -> str:
    payload = {
        "schema_version": manifest.schema_version,
        "repository_identity": manifest.repository_identity,
        "git_object_format": manifest.git_object_format,
        "git_version": manifest.git_version,
        "base": _revision_dict(manifest.base),
        "left": _revision_dict(manifest.left),
        "right": _revision_dict(manifest.right),
        "policy_digest": manifest.policy_digest,
        "intent_digest": manifest.intent_digest,
    }
    return sha256_hex(canonical_json_bytes(payload))


def _artifact_failure(context: ProposalContext) -> str | None:
    manifest = context.evidence_artifact_manifest
    if not isinstance(manifest, Mapping):
        return "invalid_artifact_manifest"
    expected_keys = {
        "schema_version",
        "git_object_format",
        "git_version",
        "base",
        "left",
        "right",
        "path_closure",
        "changed_path_count",
        "out_of_scope_changed_path_count",
        "scope_completeness",
        "artifact_integrity",
        "artifact_digest",
    }
    if set(manifest) != expected_keys or manifest.get("schema_version") != 2:
        return "invalid_artifact_manifest"
    claimed_digest = manifest.get("artifact_digest")
    if not isinstance(claimed_digest, str) or not _DIGEST_RE.fullmatch(claimed_digest):
        return "invalid_artifact_digest"
    digest_payload = {key: value for key, value in manifest.items() if key != "artifact_digest"}
    try:
        actual_digest = sha256_hex(canonical_json_bytes(digest_payload))
    except (ContractValidationError, TypeError, ValueError, UnicodeError):
        return "invalid_artifact_manifest"
    if actual_digest != claimed_digest or claimed_digest != context.evidence_artifact_digest:
        return "artifact_manifest_digest_mismatch"
    if manifest.get("git_object_format") != context.evidence_manifest.git_object_format:
        return "artifact_object_format_mismatch"
    if manifest.get("git_version") != context.evidence_manifest.git_version:
        return "artifact_git_version_mismatch"
    if manifest.get("scope_completeness") != "complete":
        return "artifact_scope_incomplete"
    if manifest.get("out_of_scope_changed_path_count") != 0:
        return "artifact_scope_incomplete"
    path_closure = manifest.get("path_closure")
    if not isinstance(path_closure, list) or any(
        not isinstance(path, str) for path in path_closure
    ):
        return "invalid_artifact_path_closure"
    if tuple(path_closure) != context.path_closure:
        return "artifact_path_closure_mismatch"
    changed_path_count = manifest.get("changed_path_count")
    if type(changed_path_count) is not int or changed_path_count != len(path_closure):
        return "artifact_changed_path_count_mismatch"
    integrity = manifest.get("artifact_integrity")
    if not isinstance(integrity, Mapping) or not integrity:
        return "invalid_artifact_integrity"
    for path, record in integrity.items():
        if not isinstance(path, str) or not path or not isinstance(record, Mapping):
            return "invalid_artifact_integrity"
        if set(record) != {"sha256", "size_bytes"}:
            return "invalid_artifact_integrity"
        digest = record.get("sha256")
        size = record.get("size_bytes")
        if not isinstance(digest, str) or not _DIGEST_RE.fullmatch(digest):
            return "invalid_artifact_integrity"
        if type(size) is not int or size < 0:
            return "invalid_artifact_integrity"
    for side in ("base", "left", "right"):
        revision = manifest.get(side)
        expected = getattr(context, side)
        if not isinstance(revision, Mapping) or revision != _revision_dict(expected):
            return f"artifact_{side}_mismatch"
    return None


def _approval_failure(context: ProposalContext, *, now: str | datetime) -> str | None:
    attestation = context.intent_attestation
    if attestation.schema_version != "v2":
        return "invalid_attestation_schema"
    if attestation.trusted_approval_source != context.trusted_approval_source:
        return "approval_source_mismatch"
    if not all(
        isinstance(value, str) and value and len(value) <= 256
        for value in (
            context.evidence_producer_id,
            context.trusted_evidence_producer_id,
            context.evidence_run_id,
            context.trusted_evidence_run_id,
            context.trusted_approval_source,
            context.trusted_left_owner_id,
            context.trusted_right_owner_id,
        )
    ):
        return "invalid_provenance_identifier"
    if not isinstance(attestation.owner_attestations, Mapping) or set(
        attestation.owner_attestations
    ) != {"left", "right"}:
        return "invalid_owner_attestations"
    try:
        now_value = _as_utc(now)
        issued_at = _as_utc(attestation.issued_at)
        expires_at = _as_utc(attestation.expires_at)
        expected = {
            "left": (
                context.trusted_left_owner_id,
                context.trusted_left_owner_attested_at,
            ),
            "right": (
                context.trusted_right_owner_id,
                context.trusted_right_owner_attested_at,
            ),
        }
        for side, (owner_id, attested_at) in expected.items():
            owner = attestation.owner_attestations[side]
            if not isinstance(owner, OwnerAttestation):
                return "invalid_owner_attestations"
            if owner.owner_id != owner_id or owner.attested_at != attested_at:
                return f"{side}_owner_binding_mismatch"
            owner_time = _as_utc(owner.attested_at)
            if not issued_at <= owner_time <= now_value < expires_at:
                return f"{side}_owner_attestation_invalid"
    except (KeyError, TypeError, ValueError):
        return "invalid_owner_attestations"
    return None


def _as_utc(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str) and value.endswith("Z"):
        result = datetime.fromisoformat(value[:-1] + "+00:00")
    else:
        raise ValueError("invalid timestamp")
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("timestamp lacks timezone")
    return result.astimezone(UTC)


def _safe_path_closure(paths: object) -> bool:
    if not isinstance(paths, tuple) or not paths:
        return False
    if len(set(paths)) != len(paths):
        return False
    for path in paths:
        if not isinstance(path, str) or not path or "\x00" in path or "\\" in path:
            return False
        if path.startswith(("/", "./", "~")) or ":" in path.split("/", 1)[0]:
            return False
        parts = path.split("/")
        if any(not part or part == ".." for part in parts):
            return False
    return True


def _same_revision(left: object, right: object) -> bool:
    return isinstance(left, Revision) and isinstance(right, Revision) and left == right


def _revision_dict(revision: Revision) -> dict[str, str]:
    return {"commit": revision.commit, "tree": revision.tree}


def _require_exact_keys(payload: Mapping[str, object], expected: set[str]) -> None:
    if set(payload) != expected:
        raise ValueError("model response fields do not match schema")


__all__ = ["propose"]
