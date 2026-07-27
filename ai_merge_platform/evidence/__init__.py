"""Read-only, fail-closed adapters for legacy merge evidence bundles.

The v1 ``ai_merge_bundle`` format is useful diagnostic material, but it has no
dependency-context or trusted provenance contract.  This adapter deliberately
keeps every accepted v1 bundle in analysis-only mode.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from typing import Mapping

from ai_merge_platform.contracts import (
    ContractValidationError,
    EvidenceManifest,
    Revision,
    canonical_json_bytes,
    sha256_hex,
)


_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_MAX_MANIFEST_BYTES = 1024 * 1024
_MAX_ARTIFACT_COUNT = 4096
_MAX_TOTAL_ARTIFACT_BYTES = 128 * 1024 * 1024
_REPOSITORY_IDENTITY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")


class BundleAdaptationError(ValueError):
    """Raised when an untrusted bundle cannot be safely adapted."""


@dataclass(frozen=True)
class TrustedBundleBinding:
    """Trusted workflow inputs used to bind an artifact to one merge attempt."""

    repository_identity: str
    policy_digest: str
    base: Revision
    left: Revision
    right: Revision
    manifest_digest: str | None = None


@dataclass(frozen=True)
class AdaptedEvidence:
    """Safe metadata available to later analysis-only consumers."""

    manifest: EvidenceManifest
    manifest_digest: str
    artifact_integrity_digest: str
    source_must_abstain: bool
    candidate_eligible: bool
    provenance_verified: bool
    abstain_reason_codes: tuple[str, ...]


def adapt_v1_bundle(bundle_directory: Path, *, binding: TrustedBundleBinding) -> AdaptedEvidence:
    """Adapt a local v1 bundle without invoking Git, GitHub, or the network.

    ``binding`` must originate from a trusted event/control-plane record, not
    from the bundle itself.  The returned evidence is permanently ineligible
    for a candidate because v1 lacks versioned dependency context and trusted
    provenance.
    """

    root = _bundle_root(bundle_directory)
    _validate_binding(binding)
    _reject_symlinks(root)
    raw_manifest = _read_file(root / "manifest.json", _MAX_MANIFEST_BYTES, "manifest")
    manifest_payload = _load_json_object(raw_manifest, "manifest")
    manifest_digest = sha256_hex(raw_manifest)
    if binding.manifest_digest is not None and manifest_digest != binding.manifest_digest:
        raise BundleAdaptationError("trusted manifest digest does not match bundle")

    _verify_artifact_integrity(root, manifest_payload)
    source_must_abstain = _require_v1_analysis_only(manifest_payload)
    intent_digest = _intent_digest(root, manifest_payload)
    manifest = _adapt_manifest(manifest_payload, binding, intent_digest)
    _verify_binding(manifest, binding)

    integrity_payload = _mapping(manifest_payload.get("artifact_integrity"), "artifact_integrity")
    return AdaptedEvidence(
        manifest=manifest,
        manifest_digest=manifest_digest,
        artifact_integrity_digest=sha256_hex(canonical_json_bytes(integrity_payload)),
        source_must_abstain=source_must_abstain,
        candidate_eligible=False,
        provenance_verified=False,
        abstain_reason_codes=(
            "V1_ANALYSIS_ONLY",
            "DEPENDENCY_CONTEXT_MISSING",
            "PROVENANCE_MISSING",
        ),
    )


def _bundle_root(value: Path) -> Path:
    try:
        root = Path(value).resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise BundleAdaptationError("bundle directory is unavailable") from error
    if not root.is_dir() or root.is_symlink():
        raise BundleAdaptationError("bundle directory is invalid")
    return root


def _validate_binding(binding: TrustedBundleBinding) -> None:
    if not isinstance(binding, TrustedBundleBinding):
        raise BundleAdaptationError("trusted bundle binding is required")
    if not isinstance(binding.repository_identity, str) or not _REPOSITORY_IDENTITY.fullmatch(
        binding.repository_identity
    ):
        raise BundleAdaptationError("trusted repository identity is invalid")
    if not isinstance(binding.policy_digest, str) or not _DIGEST.fullmatch(binding.policy_digest):
        raise BundleAdaptationError("trusted policy digest is invalid")
    if binding.manifest_digest is not None and (
        not isinstance(binding.manifest_digest, str)
        or not _DIGEST.fullmatch(binding.manifest_digest)
    ):
        raise BundleAdaptationError("trusted manifest digest is invalid")
    for side in ("base", "left", "right"):
        if not isinstance(getattr(binding, side), Revision):
            raise BundleAdaptationError(f"trusted {side} revision is invalid")


def _reject_symlinks(root: Path) -> None:
    try:
        entries = tuple(root.rglob("*"))
    except OSError as error:
        raise BundleAdaptationError("bundle cannot be enumerated") from error
    if any(entry.is_symlink() for entry in entries):
        raise BundleAdaptationError("bundle contains a symbolic link")


def _read_file(path: Path, limit: int, label: str) -> bytes:
    try:
        if not path.is_file() or path.is_symlink():
            raise BundleAdaptationError(f"{label} is missing")
        size = path.stat().st_size
        if size > limit:
            raise BundleAdaptationError(f"{label} exceeds size limit")
        return path.read_bytes()
    except OSError as error:
        raise BundleAdaptationError(f"{label} cannot be read") from error


def _load_json_object(raw: bytes, label: str) -> dict[str, object]:
    def unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise BundleAdaptationError(f"{label} contains duplicate JSON keys")
            result[key] = value
        return result

    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise BundleAdaptationError(f"{label} is not valid UTF-8 JSON") from error
    return dict(_mapping(value, label))


def _mapping(value: object, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise BundleAdaptationError(f"{label} must be an object")
    return value


def _verify_artifact_integrity(root: Path, payload: Mapping[str, object]) -> None:
    records = _mapping(payload.get("artifact_integrity"), "artifact_integrity")
    if not records or len(records) > _MAX_ARTIFACT_COUNT:
        raise BundleAdaptationError("artifact integrity records are invalid")

    declared: set[str] = set()
    total_size = 0
    for relative, record in records.items():
        _safe_relative_path(relative)
        metadata = _mapping(record, "artifact integrity record")
        if set(metadata) != {"sha256", "size_bytes"}:
            raise BundleAdaptationError("artifact integrity record fields are invalid")
        expected_digest = metadata["sha256"]
        expected_size = metadata["size_bytes"]
        if not isinstance(expected_digest, str) or not _DIGEST.fullmatch(expected_digest):
            raise BundleAdaptationError("artifact integrity digest is invalid")
        if type(expected_size) is not int or expected_size < 0:
            raise BundleAdaptationError("artifact integrity size is invalid")
        total_size += expected_size
        if total_size > _MAX_TOTAL_ARTIFACT_BYTES:
            raise BundleAdaptationError("bundle artifact total exceeds size limit")
        actual = _read_file(
            root.joinpath(*PurePosixPath(relative).parts),
            _MAX_TOTAL_ARTIFACT_BYTES,
            "artifact",
        )
        if len(actual) != expected_size or sha256_hex(actual) != expected_digest:
            raise BundleAdaptationError("artifact integrity verification failed")
        declared.add(relative)

    actual_files = {
        entry.relative_to(root).as_posix()
        for entry in root.rglob("*")
        if entry.is_file() and not entry.is_symlink()
    }
    if actual_files != declared | {"manifest.json"}:
        raise BundleAdaptationError("bundle contains missing or unexpected artifacts")


def _safe_relative_path(value: object) -> None:
    if not isinstance(value, str) or not value or "\\" in value:
        raise BundleAdaptationError("artifact path is invalid")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise BundleAdaptationError("artifact path is invalid")


def _require_v1_analysis_only(payload: Mapping[str, object]) -> bool:
    if payload.get("schema_version") != 1:
        raise BundleAdaptationError("unsupported bundle schema version")
    contract = _mapping(payload.get("ai_contract"), "ai_contract")
    if contract.get("must_abstain") is not True or contract.get("allowed_output") != "analysis_only":
        raise BundleAdaptationError("v1 bundle must declare must_abstain analysis_only")
    return True


def _intent_digest(root: Path, payload: Mapping[str, object]) -> str:
    intent = _mapping(payload.get("intent"), "intent")
    if intent.get("artifact") != "intent.json":
        raise BundleAdaptationError("intent artifact is invalid")
    raw_intent = _read_file(root / "intent.json", _MAX_MANIFEST_BYTES, "intent")
    return sha256_hex(canonical_json_bytes(_load_json_object(raw_intent, "intent")))


def _adapt_manifest(
    payload: Mapping[str, object], binding: TrustedBundleBinding, intent_digest: str
) -> EvidenceManifest:
    repository = _mapping(payload.get("repository"), "repository")
    generator = _mapping(payload.get("generator"), "generator")
    refs = _mapping(payload.get("refs"), "refs")
    merge_bases = payload.get("merge_bases")
    if not isinstance(merge_bases, list) or len(merge_bases) != 1:
        raise BundleAdaptationError("bundle must contain exactly one merge base")
    base = _revision_payload(refs, "base")
    if merge_bases[0] != base["commit"]:
        raise BundleAdaptationError("bundle merge base does not match base revision")
    adapted = {
        "schema_version": "v1",
        "repository_identity": binding.repository_identity,
        "git_object_format": repository.get("object_format"),
        "git_version": generator.get("git_version"),
        "base": base,
        "left": _revision_payload(refs, "left"),
        "right": _revision_payload(refs, "right"),
        "policy_digest": binding.policy_digest,
        "intent_digest": intent_digest,
    }
    try:
        return EvidenceManifest.from_dict(adapted)
    except ContractValidationError as error:
        raise BundleAdaptationError("bundle manifest cannot satisfy evidence contract") from error


def _revision_payload(refs: Mapping[str, object], side: str) -> dict[str, object]:
    revision = _mapping(refs.get(side), f"refs.{side}")
    if set(("commit", "tree")) - set(revision):
        raise BundleAdaptationError(f"bundle {side} revision is incomplete")
    return {"commit": revision["commit"], "tree": revision["tree"]}


def _verify_binding(manifest: EvidenceManifest, binding: TrustedBundleBinding) -> None:
    for side in ("base", "left", "right"):
        if getattr(manifest, side) != getattr(binding, side):
            raise BundleAdaptationError(f"trusted {side} revision does not match bundle")


__all__ = [
    "AdaptedEvidence",
    "BundleAdaptationError",
    "TrustedBundleBinding",
    "adapt_v1_bundle",
]
