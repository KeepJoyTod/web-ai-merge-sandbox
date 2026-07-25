"""RED integration contracts for the deterministic Git merge baseline."""

from __future__ import annotations

import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from ai_merge_bundle.gitrepo import GitRepository
from ai_merge_bundle.models import PreflightResult
from ai_merge_platform.contracts import Revision
from ai_merge_platform.candidates.git_baseline import (
    GitBaselineError,
    GitBaselineRequest,
    generate_git_baseline,
)
from ai_merge_platform.evidence_v2.collector import (
    CollectorRequest,
    CommittedIdentity,
    collect_committed_identity,
)


class TemporaryGitRepository:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.mkdir(parents=True)
        self.run("init", "--initial-branch=main")
        self.run("config", "user.name", "Git Baseline Tests")
        self.run("config", "user.email", "git-baseline-tests@example.invalid")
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

    def revision(self, commit: str) -> Revision:
        return Revision(commit=commit, tree=self.rev_parse(f"{commit}^{{tree}}"))

    def snapshot(self) -> tuple[str, str, str]:
        return (
            self.run("status", "--porcelain=v1", "--untracked-files=all").stdout,
            self.run("rev-parse", "HEAD").stdout,
            self.run("show-ref", "--head").stdout,
        )

    def object_snapshot(self) -> tuple[str, ...]:
        output = self.run(
            "cat-file",
            "--batch-all-objects",
            "--batch-check=%(objectname)",
        ).stdout
        return tuple(sorted(output.splitlines()))


class GitBaselineIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.repo = TemporaryGitRepository(
            Path(self.temporary_directory.name) / "repository"
        )

    def test_clean_baseline_returns_result_tree_and_preserves_source_repository(self) -> None:
        revisions = self.make_clean_divergence()
        source_before = self.repo.snapshot()
        objects_before = self.repo.object_snapshot()

        result = generate_git_baseline(
            GitBaselineRequest(
                repo=self.repo.path,
                base=revisions["base"],
                left=revisions["left"],
                right=revisions["right"],
                strategy_options=("diff-algorithm=histogram",),
            )
        )

        self.assertEqual(self.repo.revision(revisions["base"]), result.base)
        self.assertEqual(self.repo.revision(revisions["left"]), result.left)
        self.assertEqual(self.repo.revision(revisions["right"]), result.right)
        self.assertEqual("clean", result.status)
        self.assertRegex(result.result_tree_oid, r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
        self.assertIsNotNone(result.result_patch)
        self.assertIn("diff --git a/right.txt b/right.txt", result.result_patch)
        self.assertNotIn("diff --git a/left.txt b/left.txt", result.result_patch)
        self.assertEqual((), result.conflict_records)
        self.assertEqual((), result.conflict_types)
        self.assertEqual((), result.conflicted_paths)
        self.assertRegex(result.git_version, r"^git version ")
        self.assertEqual("ort", result.strategy)
        self.assertEqual(("diff-algorithm=histogram",), result.strategy_options)
        self.assertEqual("isolated_empty_repository_config", result.configuration_mode)
        self.assertEqual(0, result.exit_code)
        self.assertIn("isolated", result.execution_mode)
        self.assertEqual(source_before, self.repo.snapshot())
        self.assertEqual(objects_before, self.repo.object_snapshot())

    def test_clean_merge_with_informational_records_is_accepted(self) -> None:
        revisions = self.make_nontrivial_clean_divergence()

        result = generate_git_baseline(
            GitBaselineRequest(
                repo=self.repo.path,
                base=revisions["base"],
                left=revisions["left"],
                right=revisions["right"],
            )
        )

        self.assertEqual("clean", result.status)
        self.assertEqual((), result.conflict_types)
        self.assertEqual((), result.conflicted_paths)

    def test_same_fixed_input_is_deterministic_and_keeps_source_objects_unchanged(self) -> None:
        revisions = self.make_clean_divergence()
        request = GitBaselineRequest(
            repo=self.repo.path,
            base=revisions["base"],
            left=revisions["left"],
            right=revisions["right"],
        )
        objects_before = self.repo.object_snapshot()

        first = generate_git_baseline(request)
        second = generate_git_baseline(request)

        self.assertEqual(first, second)
        self.assertEqual(objects_before, self.repo.object_snapshot())

    def test_same_file_conflict_is_classified_as_content_without_mutating_source(self) -> None:
        revisions = self.make_content_conflict()
        source_before = self.repo.snapshot()

        result = generate_git_baseline(
            GitBaselineRequest(
                repo=self.repo.path,
                base=revisions["base"],
                left=revisions["left"],
                right=revisions["right"],
            )
        )

        self.assertEqual("conflicted", result.status)
        self.assertIsNone(result.result_patch)
        self.assertEqual(1, result.exit_code)
        self.assertIn("content", result.conflict_types)
        self.assertEqual(("shared.txt",), result.conflicted_paths)
        self.assertEqual(source_before, self.repo.snapshot())

    def test_modify_delete_conflict_uses_stable_conflict_type(self) -> None:
        revisions = self.make_modify_delete_conflict()

        result = generate_git_baseline(
            GitBaselineRequest(
                repo=self.repo.path,
                base=revisions["base"],
                left=revisions["left"],
                right=revisions["right"],
            )
        )

        self.assertEqual("conflicted", result.status)
        self.assertIn("modify_delete", result.conflict_types)
        self.assertEqual(("shared.txt",), result.conflicted_paths)

    def test_rename_delete_conflict_records_both_affected_paths(self) -> None:
        revisions = self.make_rename_delete_conflict()

        result = generate_git_baseline(
            GitBaselineRequest(
                repo=self.repo.path,
                base=revisions["base"],
                left=revisions["left"],
                right=revisions["right"],
            )
        )

        self.assertEqual("conflicted", result.status)
        self.assertIn("rename_delete", result.conflict_types)
        self.assertEqual(("renamed.txt", "shared.txt"), result.conflicted_paths)
        self.assertEqual("CONFLICT (rename/delete)", result.conflict_records[0].stable_type)
        self.assertEqual("rename_delete", result.conflict_records[0].category)
        self.assertEqual(("renamed.txt", "shared.txt"), result.conflict_records[0].paths)

    def test_multiple_best_merge_bases_fail_closed(self) -> None:
        self.make_criss_cross_divergence()

        with self.assertRaises(GitBaselineError):
            generate_git_baseline(
                GitBaselineRequest(
                    repo=self.repo.path,
                    left="left",
                    right="right",
                )
            )

    def test_unsafe_strategy_option_fails_closed(self) -> None:
        revisions = self.make_clean_divergence()

        with self.assertRaises(GitBaselineError):
            generate_git_baseline(
                GitBaselineRequest(
                    repo=self.repo.path,
                    base=revisions["base"],
                    left=revisions["left"],
                    right=revisions["right"],
                    strategy_options=("ours;echo unsafe",),
                )
            )

    def test_semantic_ours_strategy_option_fails_closed(self) -> None:
        revisions = self.make_content_conflict()

        with self.assertRaises(GitBaselineError):
            generate_git_baseline(
                GitBaselineRequest(
                    repo=self.repo.path,
                    base=revisions["base"],
                    left=revisions["left"],
                    right=revisions["right"],
                    strategy_options=("ours",),
                )
            )

    def test_missing_unchanged_blob_fails_result_connectivity(self) -> None:
        revisions = self.make_clean_divergence_with_unchanged_blob()
        blob_oid = self.repo.rev_parse(f"{revisions['base']}:shared.txt")
        loose_object = self.repo.path / ".git" / "objects" / blob_oid[:2] / blob_oid[2:]
        self.assertTrue(loose_object.is_file())
        loose_object.chmod(stat.S_IWRITE)
        loose_object.unlink()

        with self.assertRaises(GitBaselineError):
            generate_git_baseline(
                GitBaselineRequest(
                    repo=self.repo.path,
                    base=revisions["base"],
                    left=revisions["left"],
                    right=revisions["right"],
                )
            )

    def test_corrupt_unchanged_blob_fails_result_integrity(self) -> None:
        revisions = self.make_clean_divergence_with_unchanged_blob()
        blob_oid = self.repo.rev_parse(f"{revisions['base']}:shared.txt")
        loose_object = self.repo.path / ".git" / "objects" / blob_oid[:2] / blob_oid[2:]
        original = loose_object.read_bytes()
        self.assertGreater(len(original), 1)
        loose_object.chmod(stat.S_IWRITE)
        loose_object.write_bytes(bytes((original[0] ^ 0xFF,)) + original[1:])

        with self.assertRaises(GitBaselineError):
            generate_git_baseline(
                GitBaselineRequest(
                    repo=self.repo.path,
                    base=revisions["base"],
                    left=revisions["left"],
                    right=revisions["right"],
                )
            )

    def test_truncated_nul_protocol_fails_closed(self) -> None:
        revisions = self.make_clean_divergence()
        result_tree = self.repo.rev_parse(f"{revisions['left']}^{{tree}}")
        malformed = PreflightResult(
            status="clean",
            exit_code=0,
            result_tree_oid=result_tree,
            output=result_tree.encode("ascii") + b"\x00",
            execution_mode="isolated_temporary_object_database",
        )

        with patch.object(GitRepository, "isolated_preflight", return_value=malformed):
            with self.assertRaises(GitBaselineError):
                generate_git_baseline(
                    GitBaselineRequest(
                        repo=self.repo.path,
                        base=revisions["base"],
                        left=revisions["left"],
                        right=revisions["right"],
                    )
                )

    def test_exit_status_mismatch_fails_closed(self) -> None:
        revisions = self.make_clean_divergence()
        result_tree = self.repo.rev_parse(f"{revisions['left']}^{{tree}}")
        malformed = PreflightResult(
            status="clean",
            exit_code=1,
            result_tree_oid=result_tree,
            output=result_tree.encode("ascii") + b"\x00\x00",
            execution_mode="isolated_temporary_object_database",
        )

        with patch.object(GitRepository, "isolated_preflight", return_value=malformed):
            with self.assertRaises(GitBaselineError):
                generate_git_baseline(
                    GitBaselineRequest(
                        repo=self.repo.path,
                        base=revisions["base"],
                        left=revisions["left"],
                        right=revisions["right"],
                    )
                )

    def test_unknown_stable_conflict_type_fails_closed(self) -> None:
        revisions = self.make_clean_divergence()
        result_tree = self.repo.rev_parse(f"{revisions['left']}^{{tree}}")
        output = (
            result_tree.encode("ascii")
            + b"\x00\x00"
            + b"1\x00shared.txt\x00CONFLICT (future/new-kind)\x00detail\x00"
        )
        preflight = PreflightResult(
            status="conflicted",
            exit_code=1,
            result_tree_oid=result_tree,
            output=output,
            execution_mode="isolated_temporary_object_database",
        )

        with patch.object(GitRepository, "isolated_preflight", return_value=preflight):
            with self.assertRaises(GitBaselineError):
                generate_git_baseline(
                    GitBaselineRequest(
                        repo=self.repo.path,
                        base=revisions["base"],
                        left=revisions["left"],
                        right=revisions["right"],
                    )
                )

    def test_windows_drive_qualified_conflict_path_fails_closed(self) -> None:
        revisions = self.make_clean_divergence()
        result_tree = self.repo.rev_parse(f"{revisions['left']}^{{tree}}")
        output = (
            result_tree.encode("ascii")
            + b"\x00\x00"
            + b"1\x00C:/evil.txt\x00CONFLICT (contents)\x00detail\x00"
        )
        preflight = PreflightResult(
            status="conflicted",
            exit_code=1,
            result_tree_oid=result_tree,
            output=output,
            execution_mode="isolated_temporary_object_database",
        )

        with patch.object(GitRepository, "isolated_preflight", return_value=preflight):
            with self.assertRaises(GitBaselineError):
                generate_git_baseline(
                    GitBaselineRequest(
                        repo=self.repo.path,
                        base=revisions["base"],
                        left=revisions["left"],
                        right=revisions["right"],
                    )
                )

    def test_ref_drift_after_merge_tree_fails_closed(self) -> None:
        revisions = self.make_clean_divergence()
        collector_request = CollectorRequest(
            repo=self.repo.path,
            base=revisions["base"],
            left=revisions["left"],
            right=revisions["right"],
        )
        identity = collect_committed_identity(collector_request)
        drifted = CommittedIdentity(
            base=identity.base,
            left=Revision(commit=revisions["base"], tree=identity.base.tree),
            right=identity.right,
            git_object_format=identity.git_object_format,
            git_version=identity.git_version,
        )

        with patch(
            "ai_merge_platform.candidates.git_baseline.collect_committed_identity",
            side_effect=(identity, drifted),
        ):
            with self.assertRaises(GitBaselineError):
                generate_git_baseline(
                    GitBaselineRequest(
                        repo=self.repo.path,
                        base=revisions["base"],
                        left=revisions["left"],
                        right=revisions["right"],
                    )
                )

    def make_clean_divergence(self) -> dict[str, str]:
        self.repo.write("shared.txt", "base\n")
        base = self.repo.commit("base")

        self.repo.run("checkout", "-b", "left", base)
        self.repo.write("left.txt", "left\n")
        left = self.repo.commit("left")

        self.repo.run("checkout", "-b", "right", base)
        self.repo.write("right.txt", "right\n")
        right = self.repo.commit("right")
        return {"base": base, "left": left, "right": right}

    def make_content_conflict(self) -> dict[str, str]:
        self.repo.write("shared.txt", "value=base\n")
        base = self.repo.commit("base")

        self.repo.run("checkout", "-b", "left", base)
        self.repo.write("shared.txt", "value=left\n")
        left = self.repo.commit("left")

        self.repo.run("checkout", "-b", "right", base)
        self.repo.write("shared.txt", "value=right\n")
        right = self.repo.commit("right")
        return {"base": base, "left": left, "right": right}

    def make_clean_divergence_with_unchanged_blob(self) -> dict[str, str]:
        self.repo.write("shared.txt", "unchanged\n")
        base = self.repo.commit("base")

        self.repo.run("checkout", "-b", "left", base)
        self.repo.write("left.txt", "left\n")
        left = self.repo.commit("left")

        self.repo.run("checkout", "-b", "right", base)
        self.repo.write("right.txt", "right\n")
        right = self.repo.commit("right")
        return {"base": base, "left": left, "right": right}

    def make_nontrivial_clean_divergence(self) -> dict[str, str]:
        self.repo.write("shared.txt", "first\nmiddle\nlast\n")
        base = self.repo.commit("base")

        self.repo.run("checkout", "-b", "left", base)
        self.repo.write("shared.txt", "left\nmiddle\nlast\n")
        left = self.repo.commit("left")

        self.repo.run("checkout", "-b", "right", base)
        self.repo.write("shared.txt", "first\nmiddle\nright\n")
        right = self.repo.commit("right")
        return {"base": base, "left": left, "right": right}

    def make_modify_delete_conflict(self) -> dict[str, str]:
        self.repo.write("shared.txt", "base\n")
        base = self.repo.commit("base")

        self.repo.run("checkout", "-b", "left", base)
        self.repo.write("shared.txt", "left\n")
        left = self.repo.commit("left")

        self.repo.run("checkout", "-b", "right", base)
        self.repo.run("rm", "shared.txt")
        right = self.repo.commit("right")
        return {"base": base, "left": left, "right": right}

    def make_rename_delete_conflict(self) -> dict[str, str]:
        self.repo.write("shared.txt", "base\n")
        base = self.repo.commit("base")

        self.repo.run("checkout", "-b", "left", base)
        self.repo.run("mv", "shared.txt", "renamed.txt")
        left = self.repo.commit("left")

        self.repo.run("checkout", "-b", "right", base)
        self.repo.run("rm", "shared.txt")
        right = self.repo.commit("right")
        return {"base": base, "left": left, "right": right}

    def make_criss_cross_divergence(self) -> None:
        self.repo.write("shared.txt", "base\n")
        base = self.repo.commit("base")

        self.repo.run("checkout", "-b", "left-tip", base)
        self.repo.write("left.txt", "left\n")
        left_tip = self.repo.commit("left tip")

        self.repo.run("checkout", "-b", "right", base)
        self.repo.write("right.txt", "right\n")
        right_tip = self.repo.commit("right tip")

        self.repo.run("checkout", "-b", "left", left_tip)
        self.repo.run("merge", "--no-ff", right_tip, "-m", "left merge")

        self.repo.run("checkout", "right")
        self.repo.run("merge", "--no-ff", left_tip, "-m", "right merge")


if __name__ == "__main__":
    unittest.main()
