"""Controlled, in-memory export of committed Evidence v2 artifacts.

Only immutable Git objects are read.  The exporter never checks out a commit,
writes to the source repository, invokes repository hooks, or accesses the
network.  Any path or content that cannot be safely represented as bounded
UTF-8 evidence makes the whole export fail closed.
"""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import Mapping

from ai_merge_bundle.errors import BundleError
from ai_merge_bundle.gitrepo import GitRepository
from ai_merge_bundle.policy import (
    is_lfs_pointer,
    portable_collision_key,
    secret_match_reason,
    sensitive_path_reason,
    text_content_reason,
    unsafe_repository_path_reason,
    validate_selector,
)
from ai_merge_platform.contracts import canonical_json_bytes, sha256_hex

from .collector import (
    CollectorError,
    CollectorRequest,
    CommittedIdentity,
    collect_committed_identity,
)


class ControlledEvidenceError(ValueError):
    """Raised when a complete, controlled artifact cannot be exported."""


@dataclass(frozen=True)
class ControlledEvidenceRequest:
    """Inputs and hard resource limits for one committed-object export."""

    repo: Path
    left: str
    right: str
    base: str | None = None
    paths: tuple[str, ...] = ()
    denylist: tuple[str, ...] = ()
    max_files: int = 256
    max_blob_bytes: int = 1024 * 1024
    max_total_blob_bytes: int = 16 * 1024 * 1024
    max_artifact_bytes: int = 32 * 1024 * 1024


@dataclass(frozen=True)
class ControlledEvidenceArtifact:
    """An in-memory evidence bundle bound by canonical SHA-256 metadata."""

    manifest: Mapping[str, object]
    artifacts: Mapping[str, bytes]


@dataclass(frozen=True)
class _PathSelection:
    paths: tuple[str, ...]
    changed_path_count: int


@dataclass
class _ArtifactBudget:
    max_blob_bytes: int
    max_artifact_bytes: int
    blob_bytes: int = 0
    artifact_bytes: int = 0

    def reserve_blob(self, size: int, label: str) -> None:
        if self.blob_bytes + size > self.max_blob_bytes:
            raise ControlledEvidenceError(
                f"blob artifacts exceed max_total_blob_bytes at {label}"
            )
        self.blob_bytes += size
        self.reserve_artifact(size, label)

    def reserve_artifact(self, size: int, label: str) -> None:
        if self.artifact_bytes + size > self.max_artifact_bytes:
            raise ControlledEvidenceError(
                f"controlled artifact exceeds max_artifact_bytes at {label}"
            )
        self.artifact_bytes += size

    @property
    def remaining_artifact_bytes(self) -> int:
        return self.max_artifact_bytes - self.artifact_bytes


class _FrozenDict(dict):
    """JSON-serializable dict whose public mutation methods fail."""

    def _immutable(self, *args: object, **kwargs: object) -> None:
        del args, kwargs
        raise TypeError("controlled evidence mappings are immutable")

    __delitem__ = _immutable
    __ior__ = _immutable
    __setitem__ = _immutable
    clear = _immutable
    pop = _immutable
    popitem = _immutable
    setdefault = _immutable
    update = _immutable


class _FrozenList(list):
    """JSON-serializable list whose public mutation methods fail."""

    def _immutable(self, *args: object, **kwargs: object) -> None:
        del args, kwargs
        raise TypeError("controlled evidence sequences are immutable")

    __delitem__ = _immutable
    __iadd__ = _immutable
    __imul__ = _immutable
    __setitem__ = _immutable
    append = _immutable
    clear = _immutable
    extend = _immutable
    insert = _immutable
    pop = _immutable
    remove = _immutable
    reverse = _immutable
    sort = _immutable


def export_controlled_artifact(
    request: ControlledEvidenceRequest,
) -> ControlledEvidenceArtifact:
    """Export bounded UTF-8 diffs and snapshots from fixed B/L/R commits."""

    try:
        _validate_request(request)
        collector_request = CollectorRequest(
            repo=Path(request.repo),
            base=request.base,
            left=request.left,
            right=request.right,
        )
        identity = collect_committed_identity(collector_request)
        repository = GitRepository(Path(request.repo))
        selection = _selected_changed_paths(repository, identity, request)
        budget = _ArtifactBudget(
            max_blob_bytes=request.max_total_blob_bytes,
            max_artifact_bytes=request.max_artifact_bytes,
        )
        artifacts = _export_snapshots(
            repository, identity, selection.paths, request, budget
        )
        _export_attributes(
            repository, identity, selection.paths, request, budget, artifacts
        )
        _export_diffs(repository, identity, selection.paths, budget, artifacts)

        # Re-resolve the caller's original refs after all reads.  A moving ref
        # cannot silently produce evidence for a different review event.
        if collect_committed_identity(collector_request) != identity:
            raise ControlledEvidenceError("B/L/R revisions changed during evidence export")

        manifest = _manifest(identity, selection, artifacts)
        return ControlledEvidenceArtifact(
            manifest=_deep_freeze(manifest),
            artifacts=_FrozenDict(dict(sorted(artifacts.items()))),
        )
    except ControlledEvidenceError:
        raise
    except (BundleError, CollectorError, TypeError, ValueError, UnicodeError) as error:
        raise ControlledEvidenceError(f"controlled evidence export failed: {error}") from error


def _validate_request(request: object) -> None:
    if not isinstance(request, ControlledEvidenceRequest):
        raise ControlledEvidenceError("ControlledEvidenceRequest is required")
    if not isinstance(request.repo, (str, Path)):
        raise ControlledEvidenceError("repository path must be a string or Path")
    for name in ("left", "right"):
        value = getattr(request, name)
        if not isinstance(value, str) or not value:
            raise ControlledEvidenceError(f"{name} revision must be a non-empty string")
    if request.base is not None and (
        not isinstance(request.base, str) or not request.base
    ):
        raise ControlledEvidenceError("base revision must be non-empty when supplied")
    if not isinstance(request.paths, tuple) or any(
        not isinstance(path, str) or not path for path in request.paths
    ):
        raise ControlledEvidenceError("paths must be a tuple of non-empty strings")
    if not isinstance(request.denylist, tuple) or any(
        not isinstance(pattern, str) or not pattern for pattern in request.denylist
    ):
        raise ControlledEvidenceError("denylist must be a tuple of non-empty patterns")
    for name, minimum, maximum in (
        ("max_files", 1, 1_000),
        ("max_blob_bytes", 1, 4 * 1024 * 1024),
        ("max_total_blob_bytes", 1, 128 * 1024 * 1024),
        ("max_artifact_bytes", 1, 256 * 1024 * 1024),
    ):
        value = getattr(request, name)
        if type(value) is not int or not minimum <= value <= maximum:
            raise ControlledEvidenceError(
                f"{name} must be between {minimum} and {maximum}"
            )
    for selector in request.paths:
        validate_selector(selector)
        if sensitive_path_reason(selector):
            raise ControlledEvidenceError(f"sensitive path is not exportable: {selector}")


def _selected_changed_paths(
    repository: GitRepository,
    identity: CommittedIdentity,
    request: ControlledEvidenceRequest,
) -> _PathSelection:
    selectors = tuple(validate_selector(path) for path in request.paths)
    entries = (
        repository.changed_entries(identity.base.commit, identity.left.commit),
        repository.changed_entries(identity.base.commit, identity.right.commit),
    )
    changed_paths = {
        path
        for side_entries in entries
        for entry in side_entries
        for path in entry.paths
    }
    selected: set[str] = set()
    for side_entries in entries:
        for entry in side_entries:
            if not selectors or any(
                path == selector or path.startswith(selector + "/")
                for path in entry.paths
                for selector in selectors
            ):
                # Rename/copy endpoints form one atomic change closure.
                selected.update(entry.paths)
    if not changed_paths:
        raise ControlledEvidenceError("B/L/R contain no changed committed paths")
    if not selected:
        raise ControlledEvidenceError("path selection contains no changed committed paths")
    if len(changed_paths) > request.max_files:
        raise ControlledEvidenceError("changed path closure exceeds max_files")
    if not selected <= changed_paths:
        raise ControlledEvidenceError("path closure contains a non-changed path")
    if selected != changed_paths:
        raise ControlledEvidenceError(
            "partial changed-path evidence is analysis-only and is not exportable here"
        )

    collision_keys: dict[str, str] = {}
    for path in sorted(changed_paths):
        reason = unsafe_repository_path_reason(path)
        if reason:
            raise ControlledEvidenceError(f"unsafe repository path {path!r}: {reason}")
        if sensitive_path_reason(path):
            raise ControlledEvidenceError(f"sensitive path is not exportable: {path}")
        if any(fnmatchcase(path, pattern) for pattern in request.denylist):
            raise ControlledEvidenceError(f"denylisted path is not exportable: {path}")
        collision_key = portable_collision_key(path)
        previous = collision_keys.setdefault(collision_key, path)
        if previous != path:
            raise ControlledEvidenceError(
                f"portable path collision between {previous!r} and {path!r}"
            )
    return _PathSelection(
        paths=tuple(sorted(selected)),
        changed_path_count=len(changed_paths),
    )


def _export_snapshots(
    repository: GitRepository,
    identity: CommittedIdentity,
    paths: tuple[str, ...],
    request: ControlledEvidenceRequest,
    budget: _ArtifactBudget,
) -> dict[str, bytes]:
    artifacts: dict[str, bytes] = {}
    revisions = {
        "base": identity.base,
        "left": identity.left,
        "right": identity.right,
    }
    for path in paths:
        for side, revision in revisions.items():
            entry = repository.tree_entry(revision.commit, path)
            if entry is None:
                continue
            content = _read_controlled_blob(
                repository, entry, request.max_blob_bytes, path, budget
            )
            artifacts[f"snapshots/{side}/{path}"] = content
    return artifacts


def _export_attributes(
    repository: GitRepository,
    identity: CommittedIdentity,
    paths: tuple[str, ...],
    request: ControlledEvidenceRequest,
    budget: _ArtifactBudget,
    artifacts: dict[str, bytes],
) -> None:
    attribute_paths = _relevant_attribute_paths(paths)
    for side, revision in (
        ("base", identity.base),
        ("left", identity.left),
        ("right", identity.right),
    ):
        _require_safe_effective_attributes(
            repository, revision.commit, paths, side
        )
        for entry in repository.attribute_entries(revision.commit, attribute_paths):
            reason = unsafe_repository_path_reason(entry.path)
            if reason:
                raise ControlledEvidenceError(
                    f"unsafe attributes path {entry.path!r}: {reason}"
                )
            if sensitive_path_reason(entry.path):
                raise ControlledEvidenceError(
                    f"sensitive attributes path is not exportable: {entry.path}"
                )
            if any(fnmatchcase(entry.path, pattern) for pattern in request.denylist):
                raise ControlledEvidenceError(
                    f"denylisted attributes path is not exportable: {entry.path}"
                )
            content = _read_controlled_blob(
                repository, entry, request.max_blob_bytes, entry.path, budget
            )
            artifacts[f"attributes/{side}/{entry.path}"] = content


def _export_diffs(
    repository: GitRepository,
    identity: CommittedIdentity,
    paths: tuple[str, ...],
    budget: _ArtifactBudget,
    artifacts: dict[str, bytes],
) -> None:
    for side, revision in (("left", identity.left), ("right", identity.right)):
        remaining = budget.remaining_artifact_bytes
        if remaining <= 0:
            raise ControlledEvidenceError("no artifact budget remains for patches")
        patch = repository.patch(
            identity.base.commit,
            revision.commit,
            paths,
            stdout_limit=min(32 * 1024 * 1024, remaining + 1),
        )
        _require_safe_text(patch, f"diffs/{side}.patch")
        budget.reserve_artifact(len(patch), f"diffs/{side}.patch")
        artifacts[f"diffs/{side}.patch"] = patch


def _read_controlled_blob(
    repository: GitRepository,
    entry: object,
    max_blob_bytes: int,
    path: str,
    budget: _ArtifactBudget,
) -> bytes:
    mode = getattr(entry, "mode", None)
    object_type = getattr(entry, "object_type", None)
    oid = getattr(entry, "oid", None)
    if mode == "120000":
        raise ControlledEvidenceError(f"symlink content is not exportable: {path}")
    if mode == "160000" or object_type == "commit":
        raise ControlledEvidenceError(f"submodule content is not exportable: {path}")
    if object_type != "blob" or not isinstance(oid, str):
        raise ControlledEvidenceError(f"unsupported Git object at path: {path}")
    info = repository.object_info(oid)
    if info.size > max_blob_bytes:
        raise ControlledEvidenceError(f"blob exceeds max_blob_bytes: {path}")
    budget.reserve_blob(info.size, path)
    content = repository.read_blob(oid, info.size)
    _require_safe_text(content, path)
    if is_lfs_pointer(content):
        raise ControlledEvidenceError(f"Git LFS pointer is not exportable: {path}")
    return content


def _require_safe_text(content: bytes, label: str) -> None:
    reason = text_content_reason(content) or secret_match_reason(content)
    if reason:
        raise ControlledEvidenceError(f"unsafe content in {label}: {reason}")


def _require_safe_effective_attributes(
    repository: GitRepository,
    commit: str,
    paths: tuple[str, ...],
    side: str,
) -> None:
    records = repository.check_attributes(
        commit,
        paths,
        ("binary", "text", "merge", "diff", "filter"),
    )
    for path, values in records.items():
        binary = values["binary"]
        text = values["text"]
        merge = values["merge"]
        diff = values["diff"]
        filter_value = values["filter"]
        if binary not in {"unspecified", "unset"}:
            raise ControlledEvidenceError(
                f"Git attributes declare binary content on {side}:{path}"
            )
        if text == "unset":
            raise ControlledEvidenceError(
                f"Git attributes disable text handling on {side}:{path}"
            )
        if text not in {"unspecified", "set", "auto"}:
            raise ControlledEvidenceError(
                f"unsupported text attribute {text!r} on {side}:{path}"
            )
        if merge not in {"unspecified", "set", "text", "union"}:
            raise ControlledEvidenceError(
                f"unsafe or custom merge attribute {merge!r} on {side}:{path}"
            )
        if diff not in {"unspecified", "set"}:
            raise ControlledEvidenceError(
                f"binary or custom diff attribute {diff!r} on {side}:{path}"
            )
        if filter_value not in {"unspecified", "unset"}:
            raise ControlledEvidenceError(
                f"custom filter attribute {filter_value!r} on {side}:{path}"
            )


def _relevant_attribute_paths(paths: tuple[str, ...]) -> tuple[str, ...]:
    result = {".gitattributes"}
    for path in paths:
        parent = PurePosixPath(path).parent
        while parent != PurePosixPath("."):
            result.add(f"{parent.as_posix()}/.gitattributes")
            parent = parent.parent
    return tuple(sorted(result))


def _manifest(
    identity: CommittedIdentity,
    selection: _PathSelection,
    artifacts: Mapping[str, bytes],
) -> dict[str, object]:
    integrity = {
        path: {"sha256": sha256_hex(content), "size_bytes": len(content)}
        for path, content in sorted(artifacts.items())
    }
    manifest: dict[str, object] = {
        "schema_version": 2,
        "git_object_format": identity.git_object_format,
        "git_version": identity.git_version,
        "base": _revision_payload(identity.base.commit, identity.base.tree),
        "left": _revision_payload(identity.left.commit, identity.left.tree),
        "right": _revision_payload(identity.right.commit, identity.right.tree),
        "path_closure": list(selection.paths),
        "changed_path_count": selection.changed_path_count,
        "out_of_scope_changed_path_count": 0,
        "scope_completeness": "complete",
        "artifact_integrity": integrity,
    }
    manifest["artifact_digest"] = sha256_hex(canonical_json_bytes(manifest))
    return manifest


def _revision_payload(commit: str, tree: str) -> dict[str, str]:
    return {"commit": commit, "tree": tree}


def _deep_freeze(value: object) -> object:
    if isinstance(value, dict):
        return _FrozenDict({key: _deep_freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return _FrozenList(_deep_freeze(item) for item in value)
    return value


__all__ = [
    "ControlledEvidenceArtifact",
    "ControlledEvidenceError",
    "ControlledEvidenceRequest",
    "export_controlled_artifact",
]
