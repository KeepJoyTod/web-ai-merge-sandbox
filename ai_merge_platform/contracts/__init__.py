"""Fail-closed, versioned domain contracts for AI merge artifacts.

This module is intentionally free of Git, GitHub, network, and credential access.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import json
import re
from types import MappingProxyType
from typing import Mapping


_SUPPORTED_SCHEMA_VERSION = "v1"
_OID_PATTERN = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
_DIGEST_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class ContractValidationError(ValueError):
    """Raised when an untrusted contract payload violates its schema."""


def canonical_json_bytes(value: object) -> bytes:
    """Return the deterministic UTF-8 representation used for contract digests."""

    try:
        return json.dumps(
            value,
            allow_nan=False,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ContractValidationError("value is not canonical JSON") from error


def sha256_hex(value: bytes | bytearray) -> str:
    """Return the lowercase SHA-256 digest of bytes."""

    if not isinstance(value, (bytes, bytearray)):
        raise ContractValidationError("sha256 input must be bytes")
    return hashlib.sha256(value).hexdigest()


@dataclass(frozen=True)
class Revision:
    commit: str
    tree: str


@dataclass(frozen=True)
class OwnerAttestation:
    owner_id: str
    attested_at: str


@dataclass(frozen=True)
class EvidenceManifest:
    schema_version: str
    repository_identity: str
    git_object_format: str
    git_version: str
    base: Revision
    left: Revision
    right: Revision
    policy_digest: str
    intent_digest: str

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> "EvidenceManifest":
        data = _mapping(payload, "evidence manifest")
        _require_exact_keys(
            data,
            {
                "schema_version",
                "repository_identity",
                "git_object_format",
                "git_version",
                "base",
                "left",
                "right",
                "policy_digest",
                "intent_digest",
            },
            "evidence manifest",
        )
        object_format = _git_object_format(data["git_object_format"])
        return cls(
            schema_version=_schema_version(data["schema_version"]),
            repository_identity=_nonempty_string(
                data["repository_identity"], "repository_identity"
            ),
            git_object_format=object_format,
            git_version=_nonempty_string(data["git_version"], "git_version"),
            base=_revision(data["base"], "base", object_format),
            left=_revision(data["left"], "left", object_format),
            right=_revision(data["right"], "right", object_format),
            policy_digest=_digest(data["policy_digest"], "policy_digest"),
            intent_digest=_digest(data["intent_digest"], "intent_digest"),
        )


@dataclass(frozen=True)
class IntentAttestation:
    schema_version: str
    repository_identity: str
    artifact_digest: str
    producer_id: str
    run_id: str
    base: Revision
    left: Revision
    right: Revision
    intent_digest: str
    policy_digest: str
    trusted_approval_source: str
    owner_attestations: Mapping[str, OwnerAttestation]
    issued_at: str
    expires_at: str

    @classmethod
    def from_dict(
        cls, payload: Mapping[str, object], *, now: str | datetime
    ) -> "IntentAttestation":
        data = _mapping(payload, "intent attestation")
        _require_exact_keys(
            data,
            {
                "schema_version",
                "repository_identity",
                "artifact_digest",
                "producer_id",
                "run_id",
                "base",
                "left",
                "right",
                "intent_digest",
                "policy_digest",
                "trusted_approval_source",
                "owner_attestations",
                "issued_at",
                "expires_at",
            },
            "intent attestation",
        )
        now_value = _timestamp(now, "now")
        issued_at = _timestamp(data["issued_at"], "issued_at")
        expires_at = _timestamp(data["expires_at"], "expires_at")
        if issued_at > expires_at or now_value < issued_at or now_value >= expires_at:
            raise ContractValidationError("intent attestation is not currently valid")
        owners = _owner_attestations(data["owner_attestations"])
        for side, owner in owners.items():
            attested_at = _timestamp(owner.attested_at, f"{side}.attested_at")
            if not issued_at <= attested_at <= now_value < expires_at:
                raise ContractValidationError(
                    f"{side} owner attestation is outside the valid envelope"
                )
        return cls(
            schema_version=_intent_schema_version(data["schema_version"]),
            repository_identity=_nonempty_string(
                data["repository_identity"], "repository_identity"
            ),
            artifact_digest=_digest(data["artifact_digest"], "artifact_digest"),
            producer_id=_nonempty_string(data["producer_id"], "producer_id"),
            run_id=_nonempty_string(data["run_id"], "run_id"),
            base=_revision(data["base"], "base"),
            left=_revision(data["left"], "left"),
            right=_revision(data["right"], "right"),
            intent_digest=_digest(data["intent_digest"], "intent_digest"),
            policy_digest=_digest(data["policy_digest"], "policy_digest"),
            trusted_approval_source=_nonempty_string(
                data["trusted_approval_source"], "trusted_approval_source"
            ),
            owner_attestations=owners,
            issued_at=_timestamp_string(data["issued_at"], "issued_at"),
            expires_at=_timestamp_string(data["expires_at"], "expires_at"),
        )


@dataclass(frozen=True)
class CandidateRecord:
    schema_version: str
    decision: str
    base: Revision
    left: Revision
    right: Revision
    evidence_manifest_digest: str
    intent_digest: str
    policy_digest: str
    preimage_tree: str | None = None
    claimed_result_tree: str | None = None
    patch_format: str | None = None
    patch: str | None = None
    patch_sha256: str | None = None
    reason_code: str | None = None

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> "CandidateRecord":
        data = _mapping(payload, "candidate record")
        decision = _nonempty_string(data.get("decision"), "decision")
        common = {
            "schema_version",
            "decision",
            "base",
            "left",
            "right",
            "evidence_manifest_digest",
            "intent_digest",
            "policy_digest",
        }
        if decision == "candidate":
            _require_exact_keys(
                data,
                common | {"preimage_tree", "patch_format", "patch", "patch_sha256"},
                "candidate record",
                optional={"claimed_result_tree"},
            )
            preimage_tree = _oid(data["preimage_tree"], "preimage_tree")
            left = _revision(data["left"], "left")
            if preimage_tree != left.tree:
                raise ContractValidationError("preimage_tree must equal left.tree")
            patch = _nonempty_string(data["patch"], "patch")
            patch_digest = _digest(data["patch_sha256"], "patch_sha256")
            if sha256_hex(patch.encode("utf-8")) != patch_digest:
                raise ContractValidationError("patch_sha256 does not match patch")
            patch_format = _nonempty_string(data["patch_format"], "patch_format")
            if patch_format != "unified-diff":
                raise ContractValidationError("unsupported patch_format")
            return cls(
                schema_version=_schema_version(data["schema_version"]),
                decision=decision,
                base=_revision(data["base"], "base"),
                left=left,
                right=_revision(data["right"], "right"),
                evidence_manifest_digest=_digest(
                    data["evidence_manifest_digest"], "evidence_manifest_digest"
                ),
                intent_digest=_digest(data["intent_digest"], "intent_digest"),
                policy_digest=_digest(data["policy_digest"], "policy_digest"),
                preimage_tree=preimage_tree,
                claimed_result_tree=(
                    _oid(data["claimed_result_tree"], "claimed_result_tree")
                    if "claimed_result_tree" in data
                    else None
                ),
                patch_format=patch_format,
                patch=patch,
                patch_sha256=patch_digest,
            )
        if decision == "abstain":
            _require_exact_keys(data, common | {"reason_code"}, "candidate record")
            return cls(
                schema_version=_schema_version(data["schema_version"]),
                decision=decision,
                base=_revision(data["base"], "base"),
                left=_revision(data["left"], "left"),
                right=_revision(data["right"], "right"),
                evidence_manifest_digest=_digest(
                    data["evidence_manifest_digest"], "evidence_manifest_digest"
                ),
                intent_digest=_digest(data["intent_digest"], "intent_digest"),
                policy_digest=_digest(data["policy_digest"], "policy_digest"),
                reason_code=_nonempty_string(data["reason_code"], "reason_code"),
            )
        raise ContractValidationError("decision must be candidate or abstain")


@dataclass(frozen=True)
class VerificationReport:
    schema_version: str
    candidate_digest: str
    claimed_result_tree: str
    observed_result_tree: str
    patch_sha256: str
    status: str
    trusted_producer: str

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> "VerificationReport":
        data = _mapping(payload, "verification report")
        _require_exact_keys(
            data,
            {
                "schema_version",
                "candidate_digest",
                "claimed_result_tree",
                "observed_result_tree",
                "patch_sha256",
                "status",
                "trusted_producer",
            },
            "verification report",
        )
        status = _nonempty_string(data["status"], "status")
        if status not in {"success", "failure"}:
            raise ContractValidationError("verification status must be success or failure")
        return cls(
            schema_version=_schema_version(data["schema_version"]),
            candidate_digest=_digest(data["candidate_digest"], "candidate_digest"),
            claimed_result_tree=_oid(data["claimed_result_tree"], "claimed_result_tree"),
            observed_result_tree=_oid(data["observed_result_tree"], "observed_result_tree"),
            patch_sha256=_digest(data["patch_sha256"], "patch_sha256"),
            status=status,
            trusted_producer=_nonempty_string(
                data["trusted_producer"], "trusted_producer"
            ),
        )


def _mapping(value: object, name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise ContractValidationError(f"{name} must be a string-keyed object")
    return value


def _require_exact_keys(
    data: Mapping[str, object],
    expected: set[str],
    name: str,
    *,
    optional: set[str] | None = None,
) -> None:
    actual = set(data)
    optional = optional or set()
    if not expected <= actual <= expected | optional:
        missing = sorted(expected - actual)
        unexpected = sorted(actual - expected - optional)
        raise ContractValidationError(
            f"{name} fields mismatch: missing={missing}, unexpected={unexpected}"
        )


def _schema_version(value: object) -> str:
    schema_version = _nonempty_string(value, "schema_version")
    if schema_version != _SUPPORTED_SCHEMA_VERSION:
        raise ContractValidationError("unsupported schema_version")
    return schema_version


def _git_object_format(value: object) -> str:
    object_format = _nonempty_string(value, "git_object_format")
    if object_format not in {"sha1", "sha256"}:
        raise ContractValidationError("unsupported git_object_format")
    return object_format


def _revision(value: object, name: str, object_format: str | None = None) -> Revision:
    data = _mapping(value, name)
    _require_exact_keys(data, {"commit", "tree"}, name)
    return Revision(
        commit=_oid(data["commit"], f"{name}.commit", object_format),
        tree=_oid(data["tree"], f"{name}.tree", object_format),
    )


def _oid(value: object, name: str, object_format: str | None = None) -> str:
    oid = _nonempty_string(value, name)
    if not _OID_PATTERN.fullmatch(oid):
        raise ContractValidationError(f"{name} must be a lowercase Git object ID")
    if object_format == "sha1" and len(oid) != 40:
        raise ContractValidationError(f"{name} must be a SHA-1 object ID")
    if object_format == "sha256" and len(oid) != 64:
        raise ContractValidationError(f"{name} must be a SHA-256 object ID")
    return oid


def _digest(value: object, name: str) -> str:
    digest = _nonempty_string(value, name)
    if not _DIGEST_PATTERN.fullmatch(digest):
        raise ContractValidationError(f"{name} must be a lowercase SHA-256 digest")
    return digest


def _nonempty_string(value: object, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ContractValidationError(f"{name} must be a non-empty string")
    return value


def _timestamp(value: object, name: str) -> datetime:
    if isinstance(value, datetime):
        timestamp = value
    elif isinstance(value, str):
        timestamp = _parse_timestamp(value, name)
    else:
        raise ContractValidationError(f"{name} must be an RFC 3339 timestamp")
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ContractValidationError(f"{name} must include a timezone")
    return timestamp.astimezone(UTC)


def _intent_schema_version(value: object) -> str:
    if value != "v2":
        raise ContractValidationError("intent attestation schema_version must be v2")
    return value


def _timestamp_string(value: object, name: str) -> str:
    _timestamp(value, name)
    return _nonempty_string(value, name)


def _parse_timestamp(value: str, name: str) -> datetime:
    if not value.endswith("Z"):
        raise ContractValidationError(f"{name} must use a UTC Z suffix")
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as error:
        raise ContractValidationError(f"{name} is not a valid RFC 3339 timestamp") from error


def _owner_attestations(value: object) -> Mapping[str, OwnerAttestation]:
    data = _mapping(value, "owner_attestations")
    _require_exact_keys(data, {"left", "right"}, "owner_attestations")
    attestations: dict[str, OwnerAttestation] = {}
    for side in ("left", "right"):
        owner = _mapping(data[side], f"owner_attestations.{side}")
        _require_exact_keys(
            owner, {"owner_id", "attested_at"}, f"owner_attestations.{side}"
        )
        attestations[side] = OwnerAttestation(
            owner_id=_nonempty_string(owner["owner_id"], f"{side}.owner_id"),
            attested_at=_timestamp_string(owner["attested_at"], f"{side}.attested_at"),
        )
    return MappingProxyType(attestations)


__all__ = [
    "CandidateRecord",
    "ContractValidationError",
    "EvidenceManifest",
    "IntentAttestation",
    "VerificationReport",
    "canonical_json_bytes",
    "sha256_hex",
]
