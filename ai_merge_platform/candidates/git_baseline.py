"""Deterministic Git ``merge-tree`` candidate baseline.

The baseline runs in an isolated temporary object database and never checks
out, updates, or writes objects to the source repository.  A clean result is
only a candidate source; it is not a verification or deployment success.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from ai_merge_bundle.errors import BundleError
from ai_merge_bundle.gitrepo import GitRepository
from ai_merge_bundle.policy import unsafe_repository_path_reason
from ai_merge_platform.contracts import Revision
from ai_merge_platform.evidence_v2.collector import (
    CollectorError,
    CollectorRequest,
    CommittedIdentity,
    collect_committed_identity,
)


_ALLOWED_STRATEGY_OPTIONS = frozenset({"diff-algorithm=histogram"})
_STAGE_ENTRY = re.compile(
    rb"^([0-7]{6}) ([0-9a-f]{40}(?:[0-9a-f]{24})?) ([123])\t(.+)$"
)
_STABLE_CONFLICT_TYPE = re.compile(r"^CONFLICT \(([^)]+)\)$")


class GitBaselineError(ValueError):
    """Raised when a deterministic Git baseline cannot be proven safe."""


@dataclass(frozen=True)
class GitBaselineRequest:
    repo: Path
    left: str
    right: str
    base: str | None = None
    strategy_options: tuple[str, ...] = ()


@dataclass(frozen=True)
class GitConflictRecord:
    stable_type: str
    category: str
    paths: tuple[str, ...]


@dataclass(frozen=True)
class GitBaselineResult:
    base: Revision
    left: Revision
    right: Revision
    status: str
    result_tree_oid: str
    result_patch: str | None
    conflict_records: tuple[GitConflictRecord, ...]
    conflict_types: tuple[str, ...]
    conflicted_paths: tuple[str, ...]
    git_version: str
    strategy: str
    strategy_options: tuple[str, ...]
    configuration_mode: str
    exit_code: int
    execution_mode: str


def generate_git_baseline(request: GitBaselineRequest) -> GitBaselineResult:
    """Run one B/L/R-bound isolated ort merge and return its audit facts."""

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
        preflight = repository.isolated_preflight(
            identity.left.commit,
            identity.right.commit,
            request.strategy_options,
            {},
            base_oid=identity.base.commit,
            nul_terminated=True,
            include_result_patch=True,
        )
        if preflight.status not in {"clean", "conflicted"}:
            raise GitBaselineError(preflight.error or "isolated merge-tree failed")
        expected_exit_code = 0 if preflight.status == "clean" else 1
        if preflight.exit_code != expected_exit_code or preflight.result_tree_oid is None:
            raise GitBaselineError("merge-tree returned incomplete exit or tree semantics")
        conflict_records, conflict_types, conflicted_paths = _conflicts(
            preflight.output,
            preflight.status,
            preflight.result_tree_oid,
        )
        result_patch = _result_patch(preflight.status, preflight.result_patch)
        if collect_committed_identity(collector_request) != identity:
            raise GitBaselineError("B/L/R revisions changed during merge-tree execution")
        return GitBaselineResult(
            base=_revision(identity.base),
            left=_revision(identity.left),
            right=_revision(identity.right),
            status=preflight.status,
            result_tree_oid=preflight.result_tree_oid,
            result_patch=result_patch,
            conflict_records=conflict_records,
            conflict_types=conflict_types,
            conflicted_paths=conflicted_paths,
            git_version=identity.git_version,
            strategy="ort",
            strategy_options=request.strategy_options,
            configuration_mode="isolated_empty_repository_config",
            exit_code=preflight.exit_code,
            execution_mode=preflight.execution_mode,
        )
    except GitBaselineError:
        raise
    except (BundleError, CollectorError, TypeError, ValueError, UnicodeError) as error:
        raise GitBaselineError(f"Git baseline generation failed: {error}") from error


def _validate_request(request: object) -> None:
    if not isinstance(request, GitBaselineRequest):
        raise GitBaselineError("GitBaselineRequest is required")
    if not isinstance(request.repo, (str, Path)):
        raise GitBaselineError("repository path must be a string or Path")
    for name in ("left", "right"):
        value = getattr(request, name)
        if not isinstance(value, str) or not value:
            raise GitBaselineError(f"{name} revision must be a non-empty string")
    if request.base is not None and (
        not isinstance(request.base, str) or not request.base
    ):
        raise GitBaselineError("base revision must be non-empty when supplied")
    if not isinstance(request.strategy_options, tuple):
        raise GitBaselineError("strategy_options must be a tuple")
    if len(request.strategy_options) != len(set(request.strategy_options)):
        raise GitBaselineError("strategy_options must not contain duplicates")
    if any(
        not isinstance(option, str) or option not in _ALLOWED_STRATEGY_OPTIONS
        for option in request.strategy_options
    ):
        raise GitBaselineError("strategy option is not authorized by the baseline policy")


def _conflicts(
    output: bytes,
    status: str,
    expected_tree_oid: str,
) -> tuple[tuple[GitConflictRecord, ...], tuple[str, ...], tuple[str, ...]]:
    """Parse Git's documented NUL-delimited merge-tree protocol strictly."""

    if not output or not output.endswith(b"\0"):
        raise GitBaselineError("merge-tree output is not a complete NUL record stream")
    tokens = output.split(b"\0")
    if tokens[-1] != b"":
        raise GitBaselineError("merge-tree output is missing its terminal NUL")
    tokens.pop()
    if not tokens:
        raise GitBaselineError("merge-tree output omitted the result tree")

    tree_oid = tokens[0]
    if not re.fullmatch(rb"[0-9a-f]{40}(?:[0-9a-f]{24})?", tree_oid):
        raise GitBaselineError("merge-tree output contains an invalid result tree")
    if tree_oid.decode("ascii") != expected_tree_oid:
        raise GitBaselineError("merge-tree output tree does not match the audited result tree")

    index = 1
    stage_paths: set[str] = set()
    while index < len(tokens) and tokens[index] != b"":
        stage = _STAGE_ENTRY.fullmatch(tokens[index])
        if stage is None:
            raise GitBaselineError("merge-tree output contains a malformed stage entry")
        if len(stage.group(2)) != len(tree_oid):
            raise GitBaselineError("merge-tree stage object format does not match result tree")
        stage_paths.add(_decode_path(stage.group(4)))
        index += 1
    if index >= len(tokens) or tokens[index] != b"":
        raise GitBaselineError("merge-tree output omitted the messages separator")
    index += 1

    conflict_types: set[str] = set()
    conflict_message_paths: set[str] = set()
    conflict_records: list[GitConflictRecord] = []
    while index < len(tokens):
        raw_count = tokens[index]
        index += 1
        if not raw_count or not raw_count.isdigit():
            raise GitBaselineError("merge-tree message contains an invalid path count")
        path_count = int(raw_count)
        if path_count > 10_000 or index + path_count + 2 > len(tokens):
            raise GitBaselineError("merge-tree message is truncated or exceeds limits")
        record_paths = tuple(
            _decode_path(raw_path) for raw_path in tokens[index : index + path_count]
        )
        index += path_count
        try:
            stable_type = tokens[index].decode("ascii", errors="strict")
        except UnicodeDecodeError as error:
            raise GitBaselineError("merge-tree stable message type is not ASCII") from error
        index += 1
        detailed_message = tokens[index]
        index += 1
        if not stable_type or not detailed_message:
            raise GitBaselineError("merge-tree message omitted its type or detail")
        match = _STABLE_CONFLICT_TYPE.fullmatch(stable_type)
        if match is not None:
            category = _normalize_conflict_type(match.group(1))
            conflict_types.add(category)
            conflict_message_paths.update(record_paths)
            conflict_records.append(
                GitConflictRecord(
                    stable_type=stable_type,
                    category=category,
                    paths=record_paths,
                )
            )

    paths = stage_paths | conflict_message_paths
    if status == "clean":
        if conflict_types or stage_paths:
            raise GitBaselineError("clean merge-tree output contains conflict records")
        return (), (), ()
    if status != "conflicted" or not conflict_types or not paths:
        raise GitBaselineError("conflicted merge-tree output is incomplete")
    ordered_records = tuple(
        sorted(conflict_records, key=lambda record: (record.stable_type, record.paths))
    )
    return ordered_records, tuple(sorted(conflict_types)), tuple(sorted(paths))


def _result_patch(status: str, patch: bytes | None) -> str | None:
    if status == "conflicted":
        if patch is not None:
            raise GitBaselineError("conflicted merge-tree must not export a candidate patch")
        return None
    if status != "clean" or patch is None:
        raise GitBaselineError("clean merge-tree omitted its isolated result patch")
    try:
        return patch.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise GitBaselineError("isolated result patch is not valid UTF-8") from error


def _decode_path(raw_path: bytes) -> str:
    if not raw_path or b"\r" in raw_path or b"\n" in raw_path:
        raise GitBaselineError("merge-tree path is not safely representable")
    try:
        path = raw_path.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise GitBaselineError("merge-tree path is not valid UTF-8") from error
    reason = unsafe_repository_path_reason(path)
    if reason:
        raise GitBaselineError(f"merge-tree path is not portable: {reason}")
    return path


def _normalize_conflict_type(value: str) -> str:
    supported = {
        "contents": "content",
        "modify/delete": "modify_delete",
        "rename/delete": "rename_delete",
    }
    category = supported.get(value.strip().lower())
    if category is None:
        raise GitBaselineError("merge-tree returned an unsupported conflict type")
    return category


def _revision(value: Revision | object) -> Revision:
    return Revision(commit=getattr(value, "commit"), tree=getattr(value, "tree"))


__all__ = [
    "GitBaselineError",
    "GitBaselineRequest",
    "GitBaselineResult",
    "GitConflictRecord",
    "generate_git_baseline",
]
