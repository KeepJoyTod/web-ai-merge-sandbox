"""Fail-closed collection of immutable Git identities for Evidence v2.

The collector delegates every Git operation to ``ai_merge_bundle.GitRepository``.
It never shells out directly and returns only immutable commit/tree identities to
the platform layer.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ai_merge_bundle.errors import BundleError
from ai_merge_bundle.gitrepo import GitRepository
from ai_merge_bundle.models import Revision as GitRevision
from ai_merge_platform.contracts import Revision


class CollectorError(ValueError):
    """Raised when committed identity collection cannot be proven safe."""


@dataclass(frozen=True)
class CollectorRequest:
    """Untrusted references requested for a single three-way merge input."""

    repo: Path
    left: str
    right: str
    base: str | None = None


@dataclass(frozen=True)
class CommittedIdentity:
    """Stable B/L/R identities and the Git implementation that resolved them."""

    base: Revision
    left: Revision
    right: Revision
    git_object_format: str
    git_version: str


def collect_committed_identity(request: CollectorRequest) -> CommittedIdentity:
    """Resolve one unique, stable merge base and both committed branch heads.

    A symbolic ref is accepted only long enough to resolve it.  Every resolved
    source revision is checked again before the caller receives its immutable
    commit/tree projection, so a moving branch makes collection fail closed.
    """

    try:
        _validate_request(request)
        repository = GitRepository(Path(request.repo))
        left = repository.resolve_revision(request.left)
        right = repository.resolve_revision(request.right)
        merge_bases = repository.merge_bases(left.commit, right.commit)
        if len(merge_bases) != 1:
            raise CollectorError("exactly one best merge base is required")

        unique_base_oid = merge_bases[0]
        base = _resolve_base(repository, request.base, unique_base_oid)
        _require_ancestry(repository, base, left, right)

        # Stability covers the three identities that will be bound downstream.
        for revision in (base, left, right):
            repository.assert_revision_stable(revision)

        return CommittedIdentity(
            base=_platform_revision(base),
            left=_platform_revision(left),
            right=_platform_revision(right),
            git_object_format=repository.object_format,
            git_version=repository.git_version,
        )
    except CollectorError:
        raise
    except (BundleError, TypeError, ValueError) as error:
        raise CollectorError(f"committed identity collection failed: {error}") from error


def _validate_request(request: object) -> None:
    if not isinstance(request, CollectorRequest):
        raise CollectorError("CollectorRequest is required")
    if not isinstance(request.repo, (str, Path)):
        raise CollectorError("repository path must be a string or Path")
    for name in ("left", "right"):
        value = getattr(request, name)
        if not isinstance(value, str) or not value:
            raise CollectorError(f"{name} revision must be a non-empty string")
    if request.base is not None and (
        not isinstance(request.base, str) or not request.base
    ):
        raise CollectorError("base revision must be a non-empty string when supplied")


def _resolve_base(
    repository: GitRepository, requested_base: str | None, unique_base_oid: str
) -> GitRevision:
    if requested_base is None:
        # The OID returned by merge-base is complete and immutable by construction.
        return repository.resolve_revision(unique_base_oid)

    explicit_base = repository.resolve_revision(requested_base)
    if explicit_base.commit != unique_base_oid:
        raise CollectorError("explicit base does not equal the unique best merge base")
    return explicit_base


def _require_ancestry(
    repository: GitRepository,
    base: GitRevision,
    left: GitRevision,
    right: GitRevision,
) -> None:
    if not repository.is_ancestor(base.commit, left.commit):
        raise CollectorError("base is not an ancestor of left")
    if not repository.is_ancestor(base.commit, right.commit):
        raise CollectorError("base is not an ancestor of right")


def _platform_revision(revision: GitRevision) -> Revision:
    return Revision(commit=revision.commit, tree=revision.tree)


__all__ = [
    "CollectedIdentity",
    "CommittedIdentity",
    "CollectorError",
    "CollectorRequest",
    "collect_committed_identity",
]

# Backward-compatible descriptive alias for consumers that prefer a result name.
CollectedIdentity = CommittedIdentity
