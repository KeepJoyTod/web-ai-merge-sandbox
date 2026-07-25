"""Integration contracts for committed identity collection in Evidence v2."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from ai_merge_bundle.errors import BundleError
from ai_merge_bundle.gitrepo import GitRepository
from ai_merge_platform.contracts import Revision
from ai_merge_platform.evidence_v2.collector import (
    CollectorError,
    CollectorRequest,
    collect_committed_identity,
)


class TemporaryGitRepository:
    """Small, local-only Git fixture used to prove collector input handling."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.mkdir(parents=True)
        self.run("init", "--initial-branch=main")
        self.run("config", "user.name", "Evidence Collector Tests")
        self.run("config", "user.email", "collector-tests@example.invalid")
        self.run("config", "commit.gpgsign", "false")
        self.run("config", "core.autocrlf", "false")

    def run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", os.fspath(self.path), *arguments],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def write(self, relative_path: str, content: str) -> None:
        target = self.path / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")

    def commit(self, message: str) -> str:
        self.run("add", "--all")
        self.run("commit", "-m", message)
        return self.rev_parse("HEAD")

    def rev_parse(self, revision: str) -> str:
        return self.run("rev-parse", revision).stdout.strip()

    def checkout_new(self, branch: str, start_point: str) -> None:
        self.run("checkout", "-b", branch, start_point)

    def checkout(self, branch: str) -> None:
        self.run("checkout", branch)


class EvidenceV2CollectorIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.repo = TemporaryGitRepository(self.root / "repo")

    def test_collects_unique_base_and_exact_committed_revisions(self) -> None:
        revisions = self.make_clean_divergence()

        collected = collect_committed_identity(
            CollectorRequest(repo=self.repo.path, left="left", right="right")
        )

        self.assertEqual(self.contract_revision(revisions["base"]), collected.base)
        self.assertEqual(self.contract_revision(revisions["left"]), collected.left)
        self.assertEqual(self.contract_revision(revisions["right"]), collected.right)
        self.assertIn(collected.git_object_format, {"sha1", "sha256"})
        self.assertRegex(collected.git_version, r"^git version ")

    def test_rejects_criss_cross_history_with_multiple_best_bases(self) -> None:
        self.make_criss_cross_divergence()

        with self.assertRaises(CollectorError):
            collect_committed_identity(
                CollectorRequest(repo=self.repo.path, left="left", right="right")
            )

    def test_rejects_explicit_base_when_best_base_is_not_unique(self) -> None:
        revisions = self.make_criss_cross_divergence()

        with self.assertRaises(CollectorError):
            collect_committed_identity(
                CollectorRequest(
                    repo=self.repo.path,
                    left="left",
                    right="right",
                    base=revisions["left_tip"],
                )
            )

    def test_rejects_a_branch_that_moves_during_collection(self) -> None:
        revisions = self.make_clean_divergence(with_left_advance=True)
        original_assert_stable = GitRepository.assert_revision_stable
        moved = False

        def move_left_then_assert(repository: GitRepository, revision: object) -> None:
            nonlocal moved
            if not moved and getattr(revision, "requested", None) == "left":
                self.repo.run("update-ref", "refs/heads/left", revisions["left_advanced"])
                moved = True
            original_assert_stable(repository, revision)

        with patch.object(
            GitRepository,
            "assert_revision_stable",
            new=move_left_then_assert,
        ):
            with self.assertRaises(CollectorError):
                collect_committed_identity(
                    CollectorRequest(repo=self.repo.path, left="left", right="right")
                )

        self.assertTrue(moved)

    def test_translates_stability_check_bundle_error_to_collector_error(self) -> None:
        self.make_clean_divergence()

        with patch.object(
            GitRepository,
            "assert_revision_stable",
            side_effect=BundleError("simulated stability failure"),
        ):
            with self.assertRaises(CollectorError) as raised:
                collect_committed_identity(
                    CollectorRequest(repo=self.repo.path, left="left", right="right")
                )

        self.assertIn("stability", str(raised.exception).lower())

    def make_clean_divergence(self, *, with_left_advance: bool = False) -> dict[str, str]:
        self.repo.write("seed.txt", "root\n")
        self.repo.commit("root")
        self.repo.write("app.txt", "mode=base\n")
        base = self.repo.commit("base")

        self.repo.checkout_new("left", base)
        self.repo.write("app.txt", "mode=left\n")
        left = self.repo.commit("left change")
        left_advanced = left
        if with_left_advance:
            self.repo.write("app.txt", "mode=left-advanced\n")
            left_advanced = self.repo.commit("left advance")
            self.repo.run("checkout", "--detach", left_advanced)
            self.repo.run("update-ref", "refs/heads/left", left)

        self.repo.checkout_new("right", base)
        self.repo.write("config.txt", "region=right\n")
        right = self.repo.commit("right change")
        return {
            "base": base,
            "left": left,
            "left_advanced": left_advanced,
            "right": right,
        }

    def make_criss_cross_divergence(self) -> dict[str, str]:
        self.repo.write("shared.txt", "base\n")
        base = self.repo.commit("base")

        self.repo.checkout_new("left-tip", base)
        self.repo.write("left.txt", "left\n")
        left_tip = self.repo.commit("left tip")

        self.repo.checkout_new("right", base)
        self.repo.write("right.txt", "right\n")
        right_tip = self.repo.commit("right tip")

        self.repo.checkout_new("left", left_tip)
        self.repo.run("merge", "--no-ff", right_tip, "-m", "left merge")

        self.repo.checkout("right")
        self.repo.run("merge", "--no-ff", left_tip, "-m", "right merge")
        return {"left_tip": left_tip, "right_tip": right_tip}

    def contract_revision(self, commit: str) -> Revision:
        return Revision(
            commit=commit,
            tree=self.repo.rev_parse(f"{commit}^{{tree}}"),
        )


if __name__ == "__main__":
    unittest.main()
