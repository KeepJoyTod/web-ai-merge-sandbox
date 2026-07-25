"""Trusted, fail-closed adaptation for in-memory Evidence v2 payloads.

Evidence v2 is a narrow handoff boundary.  It accepts only the complete
versioned manifest, recomputes both canonical JSON digests, and compares all
security-relevant facts with a trusted control-plane binding.  It deliberately
does not read files, Git state, environment variables, or the network.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re
from pathlib import PurePosixPath

from ai_merge_platform.contracts import (
    ContractValidationError,
    EvidenceManifest,
    Revision,
    canonical_json_bytes,
    sha256_hex,
)
from ai_merge_platform.eligibility import (
    CandidateEligibilityDecision,
    CandidateEligibilityInput,
    evaluate_candidate_eligibility,
)


_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_REPOSITORY_IDENTITY = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$"
)
_MANIFEST_KEYS = {
    "schema_version",
    "repository_identity",
    "git_object_format",
    "git_version",
    "base",
    "left",
    "right",
    "policy_digest",
    "intent_digest",
    "producer",
    "path_closure",
    "eligibility",
}
_REVISION_KEYS = {"commit", "tree"}
_PRODUCER_KEYS = {"id", "run_id"}
_ELIGIBILITY_KEYS = {
    "dependency_context",
    "scope_completeness",
    "custom_merge_driver",
    "history",
    "content",
    "preflight_status",
    "preflight_provenance",
}


class V2EvidenceError(ValueError):
    """Raised when an untrusted Evidence v2 handoff is malformed or unbound."""


@dataclass(frozen=True)
class TrustedEvidenceV2Binding:
    """Trusted control-plane facts for exactly one evidence collection run."""

    repository_identity: str
    policy_digest: str
    base: Revision
    left: Revision
    right: Revision
    producer_id: str
    run_id: str
    manifest_digest: str


@dataclass(frozen=True)
class AdaptedEvidenceV2:
    """Validated Evidence v2 metadata available to candidate generation."""

    manifest: EvidenceManifest
    manifest_digest: str
    intent_digest: str
    path_closure: tuple[str, ...]
    eligibility: CandidateEligibilityDecision
    provenance_verified: bool


def adapt_v2_evidence(
    manifest_payload: Mapping[str, object] | object,
    intent_payload: Mapping[str, object] | object,
    *,
    binding: TrustedEvidenceV2Binding,
) -> AdaptedEvidenceV2:
    """Validate and project one fully bound Evidence v2 handoff.

    Structural defects and trust mismatches raise :class:`V2EvidenceError`.
    Eligibility state is different: valid ``partial`` or ``unknown`` evidence
    is adapted successfully but remains ineligible through the existing
    deterministic evaluator.
    """

    _validate_binding(binding)
    manifest_data = _mapping(manifest_payload, "manifest")
    intent_data = _mapping(intent_payload, "intent")
    _require_exact_keys(manifest_data, _MANIFEST_KEYS, "manifest")
    if type(manifest_data["schema_version"]) is not int or manifest_data["schema_version"] != 2:
        raise V2EvidenceError("unsupported Evidence v2 schema version")

    producer = _mapping(manifest_data["producer"], "manifest producer")
    _require_exact_keys(producer, _PRODUCER_KEYS, "manifest producer")
    producer_id = _nonempty_string(producer["id"], "producer id")
    run_id = _nonempty_string(producer["run_id"], "producer run id")

    path_closure = _path_closure(manifest_data["path_closure"])
    eligibility_data = _mapping(manifest_data["eligibility"], "manifest eligibility")
    _require_exact_keys(eligibility_data, _ELIGIBILITY_KEYS, "manifest eligibility")
    _require_revision_shapes(manifest_data)

    manifest_digest = _canonical_digest(manifest_data, "manifest")
    intent_digest = _canonical_digest(intent_data, "intent")
    manifest = _project_manifest(manifest_data)

    if manifest.intent_digest != intent_digest:
        raise V2EvidenceError("manifest intent digest does not match intent")
    _verify_binding(
        manifest=manifest,
        manifest_digest=manifest_digest,
        producer_id=producer_id,
        run_id=run_id,
        binding=binding,
    )

    eligibility = evaluate_candidate_eligibility(
        CandidateEligibilityInput(
            dependency_context=_eligibility_string(eligibility_data, "dependency_context"),
            scope_completeness=_eligibility_string(eligibility_data, "scope_completeness"),
            custom_merge_driver=_eligibility_string(eligibility_data, "custom_merge_driver"),
            history=_eligibility_string(eligibility_data, "history"),
            content=_eligibility_string(eligibility_data, "content"),
            preflight_status=_eligibility_string(eligibility_data, "preflight_status"),
            preflight_provenance=_eligibility_string(
                eligibility_data, "preflight_provenance"
            ),
        )
    )
    return AdaptedEvidenceV2(
        manifest=manifest,
        manifest_digest=manifest_digest,
        intent_digest=intent_digest,
        path_closure=path_closure,
        eligibility=eligibility,
        provenance_verified=True,
    )


def _validate_binding(binding: object) -> None:
    if not isinstance(binding, TrustedEvidenceV2Binding):
        raise V2EvidenceError("trusted Evidence v2 binding is required")
    if not isinstance(binding.repository_identity, str) or not _REPOSITORY_IDENTITY.fullmatch(
        binding.repository_identity
    ):
        raise V2EvidenceError("trusted repository identity is invalid")
    if not isinstance(binding.policy_digest, str) or not _DIGEST.fullmatch(binding.policy_digest):
        raise V2EvidenceError("trusted policy digest is invalid")
    if not isinstance(binding.manifest_digest, str) or not _DIGEST.fullmatch(
        binding.manifest_digest
    ):
        raise V2EvidenceError("trusted manifest digest is invalid")
    _nonempty_string(binding.producer_id, "trusted producer id")
    _nonempty_string(binding.run_id, "trusted run id")
    for side in ("base", "left", "right"):
        if not isinstance(getattr(binding, side), Revision):
            raise V2EvidenceError(f"trusted {side} revision is invalid")


def _mapping(value: object, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise V2EvidenceError(f"{label} must be a string-keyed object")
    return value


def _require_exact_keys(data: Mapping[str, object], expected: set[str], label: str) -> None:
    if set(data) != expected:
        raise V2EvidenceError(f"{label} fields do not match the Evidence v2 schema")


def _require_revision_shapes(manifest: Mapping[str, object]) -> None:
    for side in ("base", "left", "right"):
        _require_exact_keys(_mapping(manifest[side], f"manifest {side}"), _REVISION_KEYS, side)


def _canonical_digest(payload: Mapping[str, object], label: str) -> str:
    try:
        return sha256_hex(canonical_json_bytes(payload))
    except (ContractValidationError, TypeError, ValueError, UnicodeError) as error:
        raise V2EvidenceError(f"{label} is not canonical JSON") from error


def _project_manifest(manifest: Mapping[str, object]) -> EvidenceManifest:
    projection = {
        "schema_version": "v1",
        "repository_identity": manifest["repository_identity"],
        "git_object_format": manifest["git_object_format"],
        "git_version": manifest["git_version"],
        "base": manifest["base"],
        "left": manifest["left"],
        "right": manifest["right"],
        "policy_digest": manifest["policy_digest"],
        "intent_digest": manifest["intent_digest"],
    }
    try:
        return EvidenceManifest.from_dict(projection)
    except ContractValidationError as error:
        raise V2EvidenceError("manifest cannot satisfy the evidence projection") from error


def _verify_binding(
    *,
    manifest: EvidenceManifest,
    manifest_digest: str,
    producer_id: str,
    run_id: str,
    binding: TrustedEvidenceV2Binding,
) -> None:
    if manifest_digest != binding.manifest_digest:
        raise V2EvidenceError("trusted manifest digest does not match manifest")
    if manifest.repository_identity != binding.repository_identity:
        raise V2EvidenceError("trusted repository identity does not match manifest")
    if manifest.policy_digest != binding.policy_digest:
        raise V2EvidenceError("trusted policy digest does not match manifest")
    for side in ("base", "left", "right"):
        if getattr(manifest, side) != getattr(binding, side):
            raise V2EvidenceError(f"trusted {side} revision does not match manifest")
    if producer_id != binding.producer_id:
        raise V2EvidenceError("trusted producer does not match manifest")
    if run_id != binding.run_id:
        raise V2EvidenceError("trusted run does not match manifest")


def _path_closure(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise V2EvidenceError("path closure must be a non-empty JSON array")
    paths = tuple(value)
    if any(not isinstance(path, str) for path in paths) or len(set(paths)) != len(paths):
        raise V2EvidenceError("path closure paths must be unique strings")
    for path in paths:
        _safe_relative_path(path)
    return paths


def _safe_relative_path(path: str) -> None:
    if not path or "\\" in path or "\x00" in path:
        raise V2EvidenceError("path closure contains an invalid path")
    parsed = PurePosixPath(path)
    parts = path.split("/")
    if (
        parsed.is_absolute()
        or path.startswith("~")
        or ":" in parts[0]
        or any(part in {"", ".", ".."} for part in parts)
    ):
        raise V2EvidenceError("path closure contains an escaping path")


def _eligibility_string(data: Mapping[str, object], name: str) -> str:
    value = data[name]
    if not isinstance(value, str) or not value:
        raise V2EvidenceError(f"eligibility {name} must be a non-empty string")
    return value


def _nonempty_string(value: object, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise V2EvidenceError(f"{label} must be a non-empty string")
    return value


__all__ = [
    "AdaptedEvidenceV2",
    "TrustedEvidenceV2Binding",
    "V2EvidenceError",
    "adapt_v2_evidence",
]
