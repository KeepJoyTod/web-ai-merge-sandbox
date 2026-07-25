from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

from ai_merge_bundle.builder import BuildOptions, build_bundle
from ai_merge_bundle.errors import BundleError


class GitRepository:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.mkdir(parents=True)
        self.run("init", "--initial-branch=main")
        self.run("config", "user.name", "Security Boundary Tests")
        self.run("config", "user.email", "tests@example.invalid")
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
        return self.run("rev-parse", "HEAD").stdout.strip()

    def checkout_new(self, branch: str, start_point: str) -> None:
        self.run("checkout", "-b", branch, start_point)


class SecurityBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.repo = GitRepository(self.root / "repo")

    def build(self, output: Path, *, paths: tuple[str, ...] = ()) -> Path:
        return build_bundle(
            BuildOptions(
                repo=self.repo.path,
                left="left",
                right="right",
                output=output,
                paths=paths,
            )
        )

    def load_manifest(self, output: Path) -> dict[str, object]:
        with (output / "manifest.json").open(encoding="utf-8") as stream:
            manifest = json.load(stream)
        self.assertIsInstance(manifest, dict)
        return manifest

    def make_clean_divergence(self) -> None:
        self.repo.write("app.txt", "mode=base\n")
        self.repo.write("config.txt", "region=base\n")
        base = self.repo.commit("base")

        self.repo.checkout_new("left", base)
        self.repo.write("app.txt", "mode=left\n")
        self.repo.commit("left changes app")

        self.repo.checkout_new("right", base)
        self.repo.write("config.txt", "region=right\n")
        self.repo.commit("right changes config")

    def make_rename_divergence(self) -> None:
        self.repo.write("src/original.txt", "preserve this content\n")
        self.repo.write("right.txt", "base\n")
        base = self.repo.commit("base")

        self.repo.checkout_new("left", base)
        self.repo.run("mv", "src/original.txt", "src/renamed.txt")
        self.repo.commit("rename source file")

        self.repo.checkout_new("right", base)
        self.repo.write("right.txt", "right\n")
        self.repo.commit("right changes another file")

    def test_selecting_either_rename_endpoint_keeps_the_complete_rename(self) -> None:
        self.make_rename_divergence()

        for selector, output_name in (
            ("src/original.txt", "bundle-selected-old"),
            ("src/renamed.txt", "bundle-selected-new"),
        ):
            with self.subTest(selector=selector):
                output = self.root / output_name
                self.build(output, paths=(selector,))

                manifest = self.load_manifest(output)
                self.assertEqual(2, manifest["selection"]["selected_path_count"])
                self.assertEqual(2, manifest["selection"]["included_content_path_count"])
                rename = next(
                    change
                    for change in manifest["changes"]["left"]
                    if change["change_type"] == "rename"
                )
                self.assertEqual("src/original.txt", rename["old_path"])
                self.assertEqual("src/renamed.txt", rename["new_path"])
                self.assertTrue(rename["selection"]["selected"])
                self.assertTrue(rename["selection"]["content_included"])

                patch = (output / "diffs" / "left.patch").read_text(
                    encoding="utf-8"
                )
                self.assertIn("diff --git a/src/original.txt b/src/renamed.txt", patch)
                self.assertIn("rename from src/original.txt", patch)
                self.assertIn("rename to src/renamed.txt", patch)
                self.assertTrue(
                    (output / "snapshots" / "base" / "src" / "original.txt").is_file()
                )
                self.assertTrue(
                    (output / "snapshots" / "left" / "src" / "renamed.txt").is_file()
                )

    def test_repository_helpers_and_custom_drivers_are_never_executed(self) -> None:
        self.repo.write(
            ".gitattributes",
            "*.txt diff=sentinel filter=sentinel merge=sentinel\n",
        )
        self.repo.write("shared.txt", "base\n")
        base = self.repo.commit("base with driver attributes")

        self.repo.checkout_new("left", base)
        self.repo.write("shared.txt", "left\n")
        self.repo.commit("left changes shared file")

        self.repo.checkout_new("right", base)
        self.repo.write("shared.txt", "right\n")
        self.repo.commit("right changes shared file")

        writer = self.root / "sentinel_writer.py"
        writer.write_text(
            "from pathlib import Path\n"
            "import sys\n"
            "Path(sys.argv[1]).write_text('executed\\n', encoding='utf-8')\n",
            encoding="utf-8",
            newline="\n",
        )
        configured_helpers = {
            "diff.external": "diff-external",
            "diff.sentinel.command": "diff-command",
            "diff.sentinel.textconv": "textconv",
            "filter.sentinel.clean": "filter-clean",
            "filter.sentinel.smudge": "filter-smudge",
            "merge.sentinel.driver": "merge-driver",
        }
        sentinels: dict[str, Path] = {}
        for config_key, sentinel_name in configured_helpers.items():
            sentinel = self.root / f"{sentinel_name}.executed"
            sentinels[config_key] = sentinel
            command = shlex.join(
                (
                    Path(sys.executable).as_posix(),
                    writer.as_posix(),
                    sentinel.as_posix(),
                )
            )
            self.repo.run("config", config_key, command)
            self.assertFalse(sentinel.exists())

        output = self.root / "isolated-driver-bundle"
        self.build(output)

        for config_key, sentinel in sentinels.items():
            with self.subTest(config_key=config_key):
                self.assertFalse(
                    sentinel.exists(),
                    f"repository helper was executed for {config_key}",
                )
        manifest = self.load_manifest(output)
        self.assertIn(
            "merge.sentinel.driver",
            manifest["config"]["custom_merge_driver_keys"],
        )
        self.assertFalse(manifest["merge"]["preflight"]["custom_merge_drivers_executed"])
        self.assertTrue(
            any(
                warning["code"] == "CUSTOM_MERGE_DRIVER_NOT_EXECUTED"
                for warning in manifest["warnings"]
            )
        )

    def test_manifest_integrity_matches_every_exported_artifact(self) -> None:
        self.make_clean_divergence()
        output = self.root / "integrity-bundle"

        self.build(output)

        manifest = self.load_manifest(output)
        integrity = manifest["artifact_integrity"]
        exported_files = {
            path.relative_to(output).as_posix()
            for path in output.rglob("*")
            if path.is_file() and path.name != "manifest.json"
        }
        self.assertEqual(exported_files, set(integrity))
        for relative_path, expected in integrity.items():
            with self.subTest(artifact=relative_path):
                content = (output / relative_path).read_bytes()
                self.assertEqual(len(content), expected["size_bytes"])
                self.assertEqual(
                    hashlib.sha256(content).hexdigest(),
                    expected["sha256"],
                )

    def test_output_inside_worktree_or_git_directory_is_rejected_without_writes(self) -> None:
        self.make_clean_divergence()
        protected_cases = (
            (
                "worktree",
                self.repo.path / "nested-output",
                self.repo.path / "worktree-marker.txt",
            ),
            (
                "git-directory",
                self.repo.path / ".git" / "nested-output",
                self.repo.path / ".git" / "git-marker.txt",
            ),
        )

        for label, output, marker in protected_cases:
            with self.subTest(location=label):
                marker.write_text("preserve me\n", encoding="utf-8", newline="\n")

                with self.assertRaisesRegex(
                    BundleError,
                    "outside the source worktree and Git directory",
                ):
                    self.build(output)

                self.assertFalse(output.exists())
                self.assertEqual(
                    "preserve me\n",
                    marker.read_text(encoding="utf-8"),
                )


if __name__ == "__main__":
    unittest.main()
