"""RED integration contracts for controlled in-memory Evidence v2 artifacts."""

from __future__ import annotations

from collections.abc import Mapping
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from ai_merge_platform.contracts import canonical_json_bytes
from ai_merge_platform.evidence_v2.artifact import (
    ControlledEvidenceError,
    ControlledEvidenceRequest,
    export_controlled_artifact,
)


class TemporaryGitRepository:
    """Local-only Git fixture whose committed objects are the evidence source."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.mkdir(parents=True)
        self.run("init", "--initial-branch=main")
        self.run("config", "user.name", "Controlled Artifact Tests")
        self.run("config", "user.email", "artifact-tests@example.invalid")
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

    def write_bytes(self, relative_path: str, content: bytes) -> None:
        target = self.path / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

    def commit(self, message: str) -> str:
        self.run("add", "--all")
        self.run("commit", "-m", message)
        return self.rev_parse("HEAD")

    def rev_parse(self, revision: str) -> str:
        return self.run("rev-parse", revision).stdout.strip()

    def snapshot(self) -> tuple[str, str, str]:
        return (
            self.run("status", "--porcelain=v1", "--untracked-files=all").stdout,
            self.run("rev-parse", "HEAD").stdout,
            self.run("show-ref", "--head").stdout,
        )


class ControlledEvidenceArtifactIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.repo_count = 0

    def test_exports_committed_three_way_text_evidence_with_bound_sha256(self) -> None:
        repo, revisions = self.make_divergence(
            "src/app.py",
            base=b"mode=base\nretry=1\n",
            left=b"mode=left\nretry=1\n",
            right=b"mode=base\nretry=2\n",
        )
        source_before = repo.snapshot()

        exported = export_controlled_artifact(
            ControlledEvidenceRequest(
                repo=repo.path,
                base=revisions["base"],
                left=revisions["left"],
                right=revisions["right"],
                paths=("src/app.py",),
            )
        )

        self.assertIsInstance(exported.manifest, Mapping)
        self.assertEqual(revisions["base"], exported.manifest["base"]["commit"])
        self.assertEqual(revisions["left"], exported.manifest["left"]["commit"])
        self.assertEqual(revisions["right"], exported.manifest["right"]["commit"])
        self.assertEqual(["src/app.py"], exported.manifest["path_closure"])
        self.assertEqual("complete", exported.manifest["scope_completeness"])

        required_artifacts = {
            "diffs/left.patch",
            "diffs/right.patch",
            "attributes/base/.gitattributes",
            "attributes/left/.gitattributes",
            "attributes/right/.gitattributes",
            "snapshots/base/src/app.py",
            "snapshots/left/src/app.py",
            "snapshots/right/src/app.py",
        }
        self.assertTrue(required_artifacts <= set(exported.artifacts))
        self.assertIn(b"mode=left", exported.artifacts["diffs/left.patch"])
        self.assertIn(b"retry=2", exported.artifacts["diffs/right.patch"])
        self.assertEqual(
            b"mode=base\nretry=1\n",
            exported.artifacts["snapshots/base/src/app.py"],
        )

        integrity = exported.manifest["artifact_integrity"]
        self.assertEqual(set(exported.artifacts), set(integrity))
        for path, content in exported.artifacts.items():
            with self.subTest(path=path):
                self.assertIsInstance(content, bytes)
                self.assertEqual(len(content), integrity[path]["size_bytes"])
                self.assertEqual(
                    hashlib.sha256(content).hexdigest(),
                    integrity[path]["sha256"],
                )

        digest_payload = {
            key: value
            for key, value in exported.manifest.items()
            if key != "artifact_digest"
        }
        self.assertEqual(
            hashlib.sha256(canonical_json_bytes(digest_payload)).hexdigest(),
            exported.manifest["artifact_digest"],
        )
        with self.assertRaises(TypeError):
            exported.manifest["path_closure"].append("src/other.py")
        with self.assertRaises(TypeError):
            exported.artifacts |= {"snapshots/base/injected.txt": b"injected\n"}

        self.assertEqual(source_before, repo.snapshot())

    def test_rejects_a_narrow_path_selection_instead_of_exporting_partial_scope(self) -> None:
        repo, revisions = self.make_multi_path_divergence()

        with self.assertRaises(ControlledEvidenceError):
            export_controlled_artifact(
                ControlledEvidenceRequest(
                    repo=repo.path,
                    base=revisions["base"],
                    left=revisions["left"],
                    right=revisions["right"],
                    paths=("src/app.py",),
                )
            )

    def test_rejects_escaping_and_sensitive_paths_without_exporting_content(self) -> None:
        repo, revisions = self.make_divergence(
            ".env",
            base=b"TOKEN=base\n",
            left=b"TOKEN=left\n",
            right=b"TOKEN=right\n",
        )

        for path in ("../outside.txt", ".env"):
            with self.subTest(path=path):
                with self.assertRaises(ControlledEvidenceError):
                    export_controlled_artifact(
                        ControlledEvidenceRequest(
                            repo=repo.path,
                            base=revisions["base"],
                            left=revisions["left"],
                            right=revisions["right"],
                            paths=(path,),
                        )
                    )

    def test_rejects_binary_and_oversized_changed_files(self) -> None:
        cases = (
            ("asset.bin", b"base\x00data", b"left\x00data", b"right\x00data", 1024),
            ("large.txt", b"base\n", b"left-content-is-too-large\n", b"right\n", 8),
        )

        for path, base, left, right, max_blob_bytes in cases:
            with self.subTest(path=path):
                repo, revisions = self.make_divergence(path, base, left, right)
                with self.assertRaises(ControlledEvidenceError):
                    export_controlled_artifact(
                        ControlledEvidenceRequest(
                            repo=repo.path,
                            base=revisions["base"],
                            left=revisions["left"],
                            right=revisions["right"],
                            paths=(path,),
                            max_blob_bytes=max_blob_bytes,
                        )
                    )

    def test_rejects_secret_lfs_denylisted_and_submodule_content(self) -> None:
        lfs_pointer = (
            b"version https://git-lfs.github.com/spec/v1\n"
            b"oid sha256:" + b"1" * 64 + b"\nsize 12\n"
        )
        left_lfs_pointer = lfs_pointer.replace(b"1" * 64, b"2" * 64)
        right_lfs_pointer = lfs_pointer.replace(b"1" * 64, b"3" * 64)
        content_cases = (
            (
                "config.txt",
                b"password=base-secret\n",
                b"password=left-secret\n",
                b"password=right-secret\n",
                (),
            ),
            ("model.bin", lfs_pointer, left_lfs_pointer, right_lfs_pointer, ()),
            ("src/private.txt", b"base\n", b"left\n", b"right\n", ("src/**",)),
        )
        for path, base, left, right, denylist in content_cases:
            with self.subTest(path=path):
                repo, revisions = self.make_divergence(path, base, left, right)
                with self.assertRaises(ControlledEvidenceError):
                    export_controlled_artifact(
                        ControlledEvidenceRequest(
                            repo=repo.path,
                            base=revisions["base"],
                            left=revisions["left"],
                            right=revisions["right"],
                            paths=(path,),
                            denylist=denylist,
                        )
                    )

        repo, revisions = self.make_submodule_divergence()
        with self.assertRaises(ControlledEvidenceError):
            export_controlled_artifact(
                ControlledEvidenceRequest(
                    repo=repo.path,
                    base=revisions["base"],
                    left=revisions["left"],
                    right=revisions["right"],
                    paths=("vendor/module",),
                )
            )

    def test_rejects_custom_merge_driver_denylisted_attributes_and_blob_budget(self) -> None:
        cases = (
            {
                "attributes": b"*.txt binary\n",
                "denylist": (),
                "max_total_blob_bytes": 1024,
            },
            {
                "attributes": b"*.txt merge=ours\n",
                "denylist": (),
                "max_total_blob_bytes": 1024,
            },
            {
                "attributes": b"*.txt text eol=lf\n",
                "denylist": (".gitattributes",),
                "max_total_blob_bytes": 1024,
            },
            {
                "attributes": b"*.txt text eol=lf\n",
                "denylist": (),
                # The three snapshots consume 17 bytes; attributes must also
                # reserve from the same committed-blob budget.
                "max_total_blob_bytes": 17,
            },
        )
        for case in cases:
            with self.subTest(case=case):
                repo, revisions = self.make_divergence(
                    "app.txt",
                    b"base\n",
                    b"left\n",
                    b"right\n",
                    attributes=case["attributes"],
                )
                with self.assertRaises(ControlledEvidenceError):
                    export_controlled_artifact(
                        ControlledEvidenceRequest(
                            repo=repo.path,
                            base=revisions["base"],
                            left=revisions["left"],
                            right=revisions["right"],
                            paths=("app.txt",),
                            denylist=case["denylist"],
                            max_total_blob_bytes=case["max_total_blob_bytes"],
                        )
                    )

    def make_divergence(
        self,
        path: str,
        base: bytes,
        left: bytes,
        right: bytes,
        *,
        attributes: bytes = b"*.py text eol=lf\n",
    ) -> tuple[TemporaryGitRepository, dict[str, str]]:
        self.repo_count += 1
        repo = TemporaryGitRepository(self.root / f"repo-{self.repo_count}")
        repo.write_bytes("seed.txt", b"root\n")
        repo.commit("root")
        repo.write_bytes(".gitattributes", attributes)
        repo.write_bytes(path, base)
        base_oid = repo.commit("base")

        repo.run("checkout", "-b", "left", base_oid)
        repo.write_bytes(path, left)
        left_oid = repo.commit("left")

        repo.run("checkout", "-b", "right", base_oid)
        repo.write_bytes(path, right)
        right_oid = repo.commit("right")
        return repo, {"base": base_oid, "left": left_oid, "right": right_oid}

    def make_submodule_divergence(
        self,
    ) -> tuple[TemporaryGitRepository, dict[str, str]]:
        self.repo_count += 1
        repo = TemporaryGitRepository(self.root / f"repo-{self.repo_count}")
        repo.write_bytes("seed.txt", b"root\n")
        first_target = repo.commit("first target")
        repo.write_bytes("seed.txt", b"second\n")
        second_target = repo.commit("second target")
        repo.write_bytes("seed.txt", b"third\n")
        third_target = repo.commit("third target")

        repo.run("update-index", "--add", "--cacheinfo", f"160000,{first_target},vendor/module")
        repo.run("commit", "-m", "base gitlink")
        base_oid = repo.rev_parse("HEAD")
        repo.run("checkout", "-b", "left", base_oid)
        repo.run("update-index", "--cacheinfo", f"160000,{second_target},vendor/module")
        repo.run("commit", "-m", "left gitlink")
        left_oid = repo.rev_parse("HEAD")
        repo.run("checkout", "-b", "right", base_oid)
        repo.run("update-index", "--cacheinfo", f"160000,{third_target},vendor/module")
        repo.run("commit", "-m", "right gitlink")
        right_oid = repo.rev_parse("HEAD")
        return repo, {"base": base_oid, "left": left_oid, "right": right_oid}

    def make_multi_path_divergence(
        self,
    ) -> tuple[TemporaryGitRepository, dict[str, str]]:
        self.repo_count += 1
        repo = TemporaryGitRepository(self.root / f"repo-{self.repo_count}")
        repo.write_bytes("src/app.py", b"mode=base\n")
        repo.write_bytes("src/helper.py", b"helper=base\n")
        base_oid = repo.commit("base")

        repo.run("checkout", "-b", "left", base_oid)
        repo.write_bytes("src/app.py", b"mode=left\n")
        left_oid = repo.commit("left")

        repo.run("checkout", "-b", "right", base_oid)
        repo.write_bytes("src/helper.py", b"helper=right\n")
        right_oid = repo.commit("right")
        return repo, {"base": base_oid, "left": left_oid, "right": right_oid}


if __name__ == "__main__":
    unittest.main()
