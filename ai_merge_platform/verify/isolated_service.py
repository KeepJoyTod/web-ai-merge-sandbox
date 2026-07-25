"""Run candidate verification entirely inside one disposable worktree session."""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from ai_merge_platform.contracts import CandidateRecord

from .command import CheckSpec, run_check
from .contracts import (
    CandidateVerificationReport,
    CheckResult,
    PatchApplicationResult,
    VerificationCheck,
    VerificationContext,
)
from .service import verify_candidate
from .worktree import (
    IsolatedPatchApplyResult,
    IsolatedWorktreeSession,
    IsolatedWorktreeSessionError,
    isolated_worktree_session,
)


def verify_candidate_in_isolated_worktree(
    context: object,
    *,
    repository_path: str | Path,
    preimage_commit: str,
    path_closure: tuple[str, ...],
) -> CandidateVerificationReport:
    """Apply and verify a candidate in the same temporary detached worktree.

    Source-repository state is never used as a command cwd.  A check's cwd is
    interpreted as a repository-relative directory and revalidated after
    resolving symlinks, preventing an untrusted checkout from escaping the
    disposable worktree.
    """

    if not isinstance(context, VerificationContext):
        return _failure_report(None, "INVALID_CONTEXT", "unknown")
    claimed_tree = (
        context.candidate.claimed_result_tree
        if isinstance(context.candidate, CandidateRecord)
        else None
    )
    producer = (
        context.trusted_producer
        if isinstance(context.trusted_producer, str) and context.trusted_producer
        else "unknown"
    )
    if not isinstance(context.candidate, CandidateRecord):
        return _failure_report(claimed_tree, "INVALID_CANDIDATE", producer)

    try:
        with isolated_worktree_session(
            repository_path=repository_path,
            preimage_commit=preimage_commit,
        ) as session:
            if session.preimage_tree != context.left_tree:
                return _failure_report(claimed_tree, "PREIMAGE_TREE_MISMATCH", producer)
            report = verify_candidate(
                context,
                applier=_SessionApplier(session, path_closure),
                runner=_SessionCheckRunner(session),
            )
            if report.status != "success":
                return report
            post_check_tree = session.current_tree()
            if post_check_tree != report.observed_result_tree:
                return CandidateVerificationReport(
                    status="failure",
                    reason_code="POST_CHECK_TREE_MISMATCH",
                    claimed_result_tree=report.claimed_result_tree,
                    observed_result_tree=post_check_tree,
                    check_results=report.check_results,
                    trusted_producer=report.trusted_producer,
                )
            return report
    except IsolatedWorktreeSessionError as error:
        return _failure_report(claimed_tree, error.reason_code, producer)
    except (OSError, ValueError):
        return _failure_report(claimed_tree, "ISOLATED_WORKTREE_ERROR", producer)


class _SessionApplier:
    def __init__(self, session: IsolatedWorktreeSession, path_closure: tuple[str, ...]):
        self._session = session
        self._path_closure = path_closure

    def apply(self, candidate: CandidateRecord) -> PatchApplicationResult:
        result = self._session.apply(
            patch=candidate.patch or "",
            path_closure=self._path_closure,
        )
        return _application_result(result)


class _SessionCheckRunner:
    def __init__(self, session: IsolatedWorktreeSession):
        self._session = session

    def run(self, check: VerificationCheck) -> CheckResult:
        cwd = _worktree_cwd(self._session.path, check.cwd)
        if cwd is None:
            return CheckResult(status="failure", reason_code="invalid_check_cwd")
        result = run_check(
            CheckSpec(
                argv=check.argv,
                cwd=str(cwd),
                timeout_seconds=check.timeout_seconds,
                output_limit_bytes=check.output_limit_bytes,
            )
        )
        return CheckResult(status=result.status, reason_code=result.reason_code)


def _application_result(result: IsolatedPatchApplyResult) -> PatchApplicationResult:
    return PatchApplicationResult(
        success=result.success,
        observed_result_tree=result.observed_result_tree,
        reason_code=result.reason_code,
    )


def _worktree_cwd(worktree: Path, value: object) -> Path | None:
    if not isinstance(value, str) or not value or "\\" in value:
        return None
    relative = PurePosixPath(value)
    if relative.is_absolute() or any(part in {"", ".."} for part in relative.parts):
        return None
    try:
        root = worktree.resolve(strict=True)
        cwd = root.joinpath(*relative.parts).resolve(strict=True)
        cwd.relative_to(root)
    except (OSError, RuntimeError, ValueError):
        return None
    return cwd if cwd.is_dir() else None


def _failure_report(
    claimed_result_tree: str | None, reason_code: str, trusted_producer: str
) -> CandidateVerificationReport:
    return CandidateVerificationReport(
        status="failure",
        reason_code=reason_code,
        claimed_result_tree=claimed_result_tree,
        observed_result_tree=None,
        check_results=(),
        trusted_producer=trusted_producer,
    )


__all__ = ["verify_candidate_in_isolated_worktree"]
