"""End-to-end local checks run inside the isolated candidate worktree."""

from __future__ import annotations

import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from ai_merge_platform.contracts import CandidateRecord, Revision, sha256_hex
from ai_merge_platform.verify.contracts import VerificationCheck, VerificationContext
from ai_merge_platform.verify.isolated_service import verify_candidate_in_isolated_worktree


def _git(*arguments: str, cwd: Path | None = None) -> str:
    completed = subprocess.run(
        ["git", *arguments],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        shell=False,
    )
    return completed.stdout.strip()


class IsolatedVerifierIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary_directory.cleanup)
        self.repository = Path(self._temporary_directory.name) / "source"
        _git("init", "-q", str(self.repository))
        _git("config", "user.name", "Fixture", cwd=self.repository)
        _git("config", "user.email", "fixture@example.invalid", cwd=self.repository)
        (self.repository / "tracked.txt").write_text("base\n", encoding="utf-8")
        _git("add", "tracked.txt", cwd=self.repository)
        _git("commit", "-qm", "initial", cwd=self.repository)
        self.left_commit = _git("rev-parse", "HEAD", cwd=self.repository)
        self.left_tree = _git("rev-parse", "HEAD^{tree}", cwd=self.repository)

    def test_runs_policy_check_against_candidate_worktree_and_keeps_source_unchanged(self) -> None:
        before = self._source_snapshot()
        check = VerificationCheck(
            name="candidate-content",
            argv=(
                sys.executable,
                "-c",
                "from pathlib import Path; import sys; "
                "sys.exit(0 if Path('tracked.txt').read_text() == 'candidate\\n' else 12)",
            ),
            cwd=".",
            timeout_seconds=5.0,
            output_limit_bytes=4096,
        )

        report = verify_candidate_in_isolated_worktree(
            self._context(check),
            repository_path=self.repository,
            preimage_commit=self.left_commit,
            path_closure=("tracked.txt",),
        )

        self.assertEqual(report.status, "success")
        self.assertEqual(report.observed_result_tree is not None, True)
        self.assertEqual([result.status for result in report.check_results], ["success"])
        self.assertEqual(before, self._source_snapshot())

    def test_failed_check_returns_failure_without_mutating_source(self) -> None:
        before = self._source_snapshot()
        check = VerificationCheck(
            name="failure",
            argv=(sys.executable, "-c", "raise SystemExit(9)"),
            cwd=".",
            timeout_seconds=5.0,
            output_limit_bytes=4096,
        )

        report = verify_candidate_in_isolated_worktree(
            self._context(check),
            repository_path=self.repository,
            preimage_commit=self.left_commit,
            path_closure=("tracked.txt",),
        )

        self.assertEqual(report.status, "failure")
        self.assertEqual(report.reason_code, "CHECK_FAILED")
        self.assertEqual(before, self._source_snapshot())

    def test_check_that_changes_tracked_content_fails_tree_integrity(self) -> None:
        before = self._source_snapshot()
        check = VerificationCheck(
            name="mutates-tracked-file",
            argv=(
                sys.executable,
                "-c",
                "from pathlib import Path; Path('tracked.txt').write_text('mutated\\n');",
            ),
            cwd=".",
            timeout_seconds=5.0,
            output_limit_bytes=4096,
        )

        report = verify_candidate_in_isolated_worktree(
            self._context(check),
            repository_path=self.repository,
            preimage_commit=self.left_commit,
            path_closure=("tracked.txt",),
        )

        self.assertEqual(report.status, "failure")
        self.assertEqual(report.reason_code, "POST_CHECK_TREE_MISMATCH")
        self.assertEqual(before, self._source_snapshot())

    def _context(self, check: VerificationCheck) -> VerificationContext:
        patch = (
            "diff --git a/tracked.txt b/tracked.txt\n"
            "--- a/tracked.txt\n"
            "+++ b/tracked.txt\n"
            "@@ -1 +1 @@\n"
            "-base\n"
            "+candidate\n"
        )
        candidate = CandidateRecord.from_dict(
            {
                "schema_version": "v1",
                "decision": "candidate",
                "base": {"commit": self.left_commit, "tree": self.left_tree},
                "left": {"commit": self.left_commit, "tree": self.left_tree},
                "right": {"commit": "e" * 40, "tree": "f" * 40},
                "evidence_manifest_digest": "5" * 64,
                "intent_digest": "4" * 64,
                "policy_digest": "3" * 64,
                "preimage_tree": self.left_tree,
                "patch_format": "unified-diff",
                "patch": patch,
                "patch_sha256": sha256_hex(patch.encode("utf-8")),
            }
        )
        return VerificationContext(
            candidate=candidate,
            left_tree=self.left_tree,
            required_checks=(check,),
            trusted_producer="local-isolated-verifier",
        )

    def _source_snapshot(self) -> tuple[str, str, str]:
        git_dir = self.repository / ".git"
        return (
            _git("status", "--porcelain=v1", cwd=self.repository),
            hashlib.sha256((git_dir / "index").read_bytes()).hexdigest(),
            _git("show-ref", "--head", cwd=self.repository),
        )


if __name__ == "__main__":
    unittest.main()
