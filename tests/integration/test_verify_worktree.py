"""Integration tests for applying a candidate patch without mutating its source repo."""

from __future__ import annotations

import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest

from ai_merge_platform.verify.worktree import (
    apply_in_isolated_worktree,
    isolated_worktree_session,
)


def _run(*arguments: str, cwd: Path | None = None) -> str:
    completed = subprocess.run(
        list(arguments),
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        shell=False,
    )
    return completed.stdout.strip()


def _object_snapshot(git_dir: Path) -> dict[str, str]:
    objects = git_dir / "objects"
    return {
        path.relative_to(objects).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(objects.rglob("*"))
        if path.is_file()
    }


class IsolatedWorktreePatchApplicationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary_directory.cleanup)
        self.repository = Path(self._temporary_directory.name) / "source"
        _run("git", "init", "-q", str(self.repository))
        _run("git", "config", "user.name", "Fixture", cwd=self.repository)
        _run("git", "config", "user.email", "fixture@example.invalid", cwd=self.repository)
        (self.repository / "tracked.txt").write_text("base\n", encoding="utf-8")
        _run("git", "add", "tracked.txt", cwd=self.repository)
        _run("git", "commit", "-qm", "initial", cwd=self.repository)
        self.preimage_commit = _run("git", "rev-parse", "HEAD", cwd=self.repository)
        self.preimage_tree = _run("git", "rev-parse", "HEAD^{tree}", cwd=self.repository)

    def test_applies_patch_in_detached_worktree_and_keeps_source_unchanged(self) -> None:
        before = self._source_snapshot()

        result = apply_in_isolated_worktree(
            repository_path=self.repository,
            preimage_commit=self.preimage_commit,
            patch=_valid_patch(),
            path_closure=("tracked.txt",),
        )

        self.assertTrue(result.success)
        self.assertIsNotNone(result.observed_result_tree)
        self.assertNotEqual(self.preimage_tree, result.observed_result_tree)
        self.assertIsNone(result.reason_code)
        self.assertEqual(before, self._source_snapshot())

    def test_rejects_unknown_preimage_without_mutating_source(self) -> None:
        before = self._source_snapshot()

        result = apply_in_isolated_worktree(
            repository_path=self.repository,
            preimage_commit="0" * 40,
            patch=_valid_patch(),
            path_closure=("tracked.txt",),
        )

        self.assertFalse(result.success)
        self.assertIsNone(result.observed_result_tree)
        self.assertEqual("PREIMAGE_NOT_AVAILABLE", result.reason_code)
        self.assertEqual(before, self._source_snapshot())

    def test_rejects_patch_outside_path_closure_without_mutating_source(self) -> None:
        before = self._source_snapshot()
        escaped_patch = _valid_patch().replace("tracked.txt", "outside.txt")

        result = apply_in_isolated_worktree(
            repository_path=self.repository,
            preimage_commit=self.preimage_commit,
            patch=escaped_patch,
            path_closure=("tracked.txt",),
        )

        self.assertFalse(result.success)
        self.assertIsNone(result.observed_result_tree)
        self.assertEqual("PATCH_PRECHECK_FAILED", result.reason_code)
        self.assertEqual(before, self._source_snapshot())

    def test_returns_failure_when_git_apply_rejects_preimage(self) -> None:
        before = self._source_snapshot()
        wrong_preimage_patch = _valid_patch().replace("-base", "-missing")

        result = apply_in_isolated_worktree(
            repository_path=self.repository,
            preimage_commit=self.preimage_commit,
            patch=wrong_preimage_patch,
            path_closure=("tracked.txt",),
        )

        self.assertFalse(result.success)
        self.assertIsNone(result.observed_result_tree)
        self.assertEqual("GIT_APPLY_CHECK_FAILED", result.reason_code)
        self.assertEqual(before, self._source_snapshot())

    def test_session_exposes_candidate_content_to_a_trusted_check_before_cleanup(self) -> None:
        before = self._source_snapshot()
        session_path: Path

        with isolated_worktree_session(
            repository_path=self.repository,
            preimage_commit=self.preimage_commit,
        ) as session:
            session_path = session.path
            self.assertEqual(self.preimage_tree, session.preimage_tree)
            result = session.apply(
                patch=_valid_patch(),
                path_closure=("tracked.txt",),
            )
            self.assertTrue(result.success)
            self.assertEqual("candidate\n", (session.path / "tracked.txt").read_text(encoding="utf-8"))

        self.assertFalse(session_path.exists())
        self.assertEqual(before, self._source_snapshot())

    def test_session_exception_exit_keeps_source_unchanged(self) -> None:
        before = self._source_snapshot()
        session_path: Path

        with self.assertRaisesRegex(RuntimeError, "trusted check failed"):
            with isolated_worktree_session(
                repository_path=self.repository,
                preimage_commit=self.preimage_commit,
            ) as session:
                session_path = session.path
                result = session.apply(
                    patch=_valid_patch(),
                    path_closure=("tracked.txt",),
                )
                self.assertTrue(result.success)
                raise RuntimeError("trusted check failed")

        self.assertFalse(session_path.exists())
        self.assertEqual(before, self._source_snapshot())

    def _source_snapshot(self) -> dict[str, object]:
        git_dir = Path(_run("git", "rev-parse", "--git-dir", cwd=self.repository))
        if not git_dir.is_absolute():
            git_dir = self.repository / git_dir
        return {
            "status": _run("git", "status", "--porcelain=v1", cwd=self.repository),
            "index_tree": _run("git", "write-tree", cwd=self.repository),
            "index_bytes": hashlib.sha256((git_dir / "index").read_bytes()).hexdigest(),
            "refs": _run("git", "show-ref", "--head", cwd=self.repository),
            "objects": _object_snapshot(git_dir),
        }


def _valid_patch() -> str:
    return """diff --git a/tracked.txt b/tracked.txt
--- a/tracked.txt
+++ b/tracked.txt
@@ -1 +1 @@
-base
+candidate
"""


if __name__ == "__main__":
    unittest.main()
