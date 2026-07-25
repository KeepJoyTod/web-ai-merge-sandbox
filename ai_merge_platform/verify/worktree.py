"""Apply a vetted candidate patch in a disposable, detached Git worktree.

The source repository is used only to prove that the exact preimage commit is
available.  Every operation which can change an index or create an object runs
inside a fresh local clone, so a verifier cannot alter the caller's worktree,
refs, index, or object database.
"""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Iterator, Protocol

from ai_merge_platform.model.patch import PatchPrecheckError, precheck_unified_diff_patch


_OID = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
_GIT_TIMEOUT_SECONDS = 30
_PROCESS_ENVIRONMENT_ALLOWLIST = frozenset(
    {
        "COMSPEC",
        "LANG",
        "LC_ALL",
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "TZ",
        "WINDIR",
    }
)


@dataclass(frozen=True)
class IsolatedPatchApplyResult:
    """The limited observable output of an isolated patch application."""

    success: bool
    observed_result_tree: str | None
    reason_code: str | None


class IsolatedPatchApplier(Protocol):
    """Trusted boundary used by the higher-level verification service."""

    def apply(
        self,
        *,
        repository_path: str | Path,
        preimage_commit: str,
        patch: str,
        path_closure: Iterable[str],
    ) -> IsolatedPatchApplyResult:
        """Apply one canonical patch without changing the source repository."""


class IsolatedWorktreeSessionError(RuntimeError):
    """A session setup failure represented by a stable, non-sensitive code."""

    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


@dataclass
class IsolatedWorktreeSession:
    """One disposable detached worktree available to trusted verification checks.

    ``path`` becomes useful only after :meth:`apply` returns a success result.
    It is deliberately valid only for the lifetime of the owning context manager.
    ``preimage_tree`` is recomputed in the isolated worktree rather than copied
    from a candidate record.
    """

    path: Path
    preimage_tree: str
    _environment: dict[str, str]
    _hooks_path: Path
    _patch_attempted: bool = False

    def apply(
        self, *, patch: str, path_closure: Iterable[str]
    ) -> IsolatedPatchApplyResult:
        """Apply exactly one prechecked patch and expose its observed tree."""

        if self._patch_attempted:
            return _failure("PATCH_ALREADY_ATTEMPTED")
        self._patch_attempted = True
        try:
            precheck_unified_diff_patch(patch, path_closure)
        except PatchPrecheckError:
            return _failure("PATCH_PRECHECK_FAILED")

        try:
            patch_file = self.path.parent / "candidate.patch"
            with patch_file.open("w", encoding="utf-8", newline="\n") as file:
                file.write(patch)
            if not _git_succeeds(
                (
                    "-C",
                    str(self.path),
                    "apply",
                    "--check",
                    "--whitespace=nowarn",
                    "--",
                    str(patch_file),
                ),
                environment=self._environment,
                hooks_path=self._hooks_path,
            ):
                return _failure("GIT_APPLY_CHECK_FAILED")
            if not _git_succeeds(
                (
                    "-C",
                    str(self.path),
                    "apply",
                    "--index",
                    "--whitespace=nowarn",
                    "--",
                    str(patch_file),
                ),
                environment=self._environment,
                hooks_path=self._hooks_path,
            ):
                return _failure("GIT_APPLY_FAILED")
            observed_tree = _git_stdout(
                ("-C", str(self.path), "write-tree"),
                environment=self._environment,
                hooks_path=self._hooks_path,
            )
            if observed_tree is None or _OID.fullmatch(observed_tree) is None:
                return _failure("RESULT_TREE_UNAVAILABLE")
            return IsolatedPatchApplyResult(
                success=True,
                observed_result_tree=observed_tree,
                reason_code=None,
            )
        except (OSError, ValueError, subprocess.SubprocessError):
            return _failure("ISOLATED_WORKTREE_ERROR")

    def current_tree(self) -> str | None:
        """Return the current worktree tree after a trusted check has finished.

        Checks execute untrusted candidate code.  The verifier must re-read the
        worktree after every check phase rather than assume the post-apply tree
        is still authoritative.  Refreshing the disposable index intentionally
        includes tracked and untracked changes, so either category invalidates
        a candidate whose claimed result tree no longer matches.
        """

        try:
            if not _git_succeeds(
                ("-C", str(self.path), "add", "-A"),
                environment=self._environment,
                hooks_path=self._hooks_path,
            ):
                return None
            observed_tree = _git_stdout(
                ("-C", str(self.path), "write-tree"),
                environment=self._environment,
                hooks_path=self._hooks_path,
            )
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        return observed_tree if observed_tree is not None and _OID.fullmatch(observed_tree) else None


@contextmanager
def isolated_worktree_session(
    *, repository_path: str | Path, preimage_commit: str
) -> Iterator[IsolatedWorktreeSession]:
    """Yield a disposable detached worktree for one candidate and its checks.

    Setup performs no source writes.  The temporary clone owns all later index
    and object mutations, and the context manager removes it even if a trusted
    verifier raises an exception.
    """

    source = _local_repository_path(repository_path)
    if source is None:
        raise IsolatedWorktreeSessionError("SOURCE_REPOSITORY_UNAVAILABLE")
    if not _is_available_commit(source, preimage_commit):
        raise IsolatedWorktreeSessionError("PREIMAGE_NOT_AVAILABLE")

    try:
        with tempfile.TemporaryDirectory(prefix="ai-merge-verify-") as temporary_root:
            root = Path(temporary_root)
            global_config = root / "empty-global.gitconfig"
            global_config.write_text("", encoding="utf-8")
            environment = _isolated_environment(global_config)
            hooks_path = root / "hooks"
            clone = root / "clone"
            worktree = root / "worktree"
            if not _git_succeeds(
                ("clone", "--no-local", "--no-hardlinks", "--no-checkout", "--", str(source), str(clone)),
                environment=environment,
                hooks_path=hooks_path,
            ):
                raise IsolatedWorktreeSessionError("CLONE_FAILED")
            if not _git_succeeds(
                ("-C", str(clone), "worktree", "add", "--detach", "--", str(worktree), preimage_commit),
                environment=environment,
                hooks_path=hooks_path,
            ):
                raise IsolatedWorktreeSessionError("WORKTREE_ADD_FAILED")
            preimage_tree = _git_stdout(
                (
                    "-C",
                    str(worktree),
                    "rev-parse",
                    "--verify",
                    "--end-of-options",
                    f"{preimage_commit}^{{tree}}",
                ),
                environment=environment,
                hooks_path=hooks_path,
            )
            if preimage_tree is None or _OID.fullmatch(preimage_tree) is None:
                raise IsolatedWorktreeSessionError("PREIMAGE_TREE_UNAVAILABLE")
            yield IsolatedWorktreeSession(
                path=worktree,
                preimage_tree=preimage_tree,
                _environment=environment,
                _hooks_path=hooks_path,
            )
    except IsolatedWorktreeSessionError:
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise IsolatedWorktreeSessionError("ISOLATED_WORKTREE_ERROR") from error


def apply_in_isolated_worktree(
    *,
    repository_path: str | Path,
    preimage_commit: str,
    patch: str,
    path_closure: Iterable[str],
) -> IsolatedPatchApplyResult:
    """Precheck and apply a patch in a disposable clone's detached worktree.

    The patch is written to a temporary file and passed to Git as an argv item;
    it is never evaluated as shell input.  All failure details collapse to
    stable reason codes so callers do not expose local paths or Git output.
    """

    try:
        closure: Iterable[str] | object
        if isinstance(path_closure, (str, bytes)):
            closure = path_closure
        else:
            closure = tuple(path_closure)
        precheck_unified_diff_patch(patch, closure)
    except (PatchPrecheckError, TypeError):
        return _failure("PATCH_PRECHECK_FAILED")

    try:
        with isolated_worktree_session(
            repository_path=repository_path,
            preimage_commit=preimage_commit,
        ) as session:
            return session.apply(patch=patch, path_closure=closure)
    except IsolatedWorktreeSessionError as error:
        return _failure(error.reason_code)
    except (OSError, ValueError, subprocess.SubprocessError):
        return _failure("ISOLATED_WORKTREE_ERROR")


def _failure(reason_code: str) -> IsolatedPatchApplyResult:
    return IsolatedPatchApplyResult(
        success=False,
        observed_result_tree=None,
        reason_code=reason_code,
    )


def _local_repository_path(value: str | Path) -> Path | None:
    if not isinstance(value, (str, Path)):
        return None
    try:
        path = Path(value).resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    return path if path.is_dir() else None


def _is_available_commit(repository: Path, preimage_commit: str) -> bool:
    if not isinstance(preimage_commit, str) or _OID.fullmatch(preimage_commit) is None:
        return False
    resolved = _git_stdout(
        ("-C", str(repository), "rev-parse", "--verify", "--end-of-options", f"{preimage_commit}^{{commit}}"),
        environment=_read_only_environment(),
        hooks_path=None,
    )
    return resolved == preimage_commit


def _git_succeeds(
    arguments: tuple[str, ...], *, environment: dict[str, str], hooks_path: Path | None
) -> bool:
    return _run_git(arguments, environment=environment, hooks_path=hooks_path).returncode == 0


def _git_stdout(
    arguments: tuple[str, ...], *, environment: dict[str, str], hooks_path: Path | None
) -> str | None:
    completed = _run_git(arguments, environment=environment, hooks_path=hooks_path)
    if completed.returncode != 0:
        return None
    return completed.stdout.decode("ascii", errors="strict").strip()


def _run_git(
    arguments: tuple[str, ...], *, environment: dict[str, str], hooks_path: Path | None
) -> subprocess.CompletedProcess[bytes]:
    command = ["git"]
    if hooks_path is not None:
        command.extend(("-c", f"core.hooksPath={hooks_path}"))
    command.extend(arguments)
    return subprocess.run(
        command,
        check=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=False,
        env=environment,
        timeout=_GIT_TIMEOUT_SECONDS,
    )


def _read_only_environment() -> dict[str, str]:
    """Return the minimal host-independent environment for local Git calls.

    The execution runner supplies its own empty HOME and temporary storage.
    This local fallback must not inherit credentials or routing from the host,
    including GitHub/Actions/OIDC tokens, cloud credentials, proxies, SSH
    agents, user Git configuration, or arbitrary ``GIT_*`` overrides.
    """

    environment = {
        key: value
        for key, value in os.environ.items()
        if key.upper() in _PROCESS_ENVIRONMENT_ALLOWLIST
    }
    environment["GIT_TERMINAL_PROMPT"] = "0"
    return environment


def _isolated_environment(global_config: Path) -> dict[str, str]:
    environment = _read_only_environment()
    environment["GIT_CONFIG_NOSYSTEM"] = "1"
    environment["GIT_CONFIG_GLOBAL"] = str(global_config)
    return environment


__all__ = [
    "IsolatedPatchApplier",
    "IsolatedPatchApplyResult",
    "IsolatedWorktreeSession",
    "IsolatedWorktreeSessionError",
    "apply_in_isolated_worktree",
    "isolated_worktree_session",
]
