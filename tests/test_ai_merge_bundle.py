from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OID_PATTERN = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")


class GitRepository:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.mkdir(parents=True)
        self.run("init", "--initial-branch=main")
        self.run("config", "user.name", "AI Merge Bundle Tests")
        self.run("config", "user.email", "tests@example.invalid")
        self.run("config", "commit.gpgsign", "false")
        self.run("config", "core.autocrlf", "false")

    def run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", os.fspath(self.path), *args],
            check=check,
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


class AiMergeBundleTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.repo = GitRepository(self.root / "repo")

    def make_clean_divergence(self) -> dict[str, str]:
        self.repo.write("seed.txt", "root\n")
        root = self.repo.commit("root")
        self.repo.write("app.txt", "mode=base\n")
        self.repo.write("config.txt", "region=base\n")
        base = self.repo.commit("base")

        self.repo.checkout_new("left", base)
        self.repo.write("app.txt", "mode=left\n")
        left = self.repo.commit("left changes app")

        self.repo.checkout_new("right", base)
        self.repo.write("config.txt", "region=right\n")
        right = self.repo.commit("right changes config")
        return {"root": root, "base": base, "left": left, "right": right}

    def make_conflicting_divergence(self) -> dict[str, str]:
        self.repo.write("shared.txt", "value=base\n")
        base = self.repo.commit("base")

        self.repo.checkout_new("left", base)
        self.repo.write("shared.txt", "value=left\n")
        left = self.repo.commit("left changes shared value")

        self.repo.checkout_new("right", base)
        self.repo.write("shared.txt", "value=right\n")
        right = self.repo.commit("right changes shared value")
        return {"base": base, "left": left, "right": right}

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
        left = self.repo.rev_parse("left")

        self.repo.checkout("right")
        self.repo.run("merge", "--no-ff", left_tip, "-m", "right merge")
        right = self.repo.rev_parse("right")
        merge_bases = self.repo.run(
            "merge-base", "--all", left, right
        ).stdout.splitlines()
        self.assertCountEqual([left_tip, right_tip], merge_bases)
        return {
            "base": base,
            "left_tip": left_tip,
            "right_tip": right_tip,
            "left": left,
            "right": right,
        }

    def build(
        self,
        output: Path,
        *,
        base: str | None = None,
        intent_file: Path | None = None,
        paths: tuple[str, ...] = (),
    ) -> None:
        from ai_merge_bundle.builder import BuildOptions, build_bundle

        options = BuildOptions(
            repo=self.repo.path,
            left="left",
            right="right",
            output=output,
            base=base,
            paths=paths,
            intent_file=intent_file,
            strategy_options=(),
        )
        build_bundle(options)

    def run_cli(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        current_python_path = environment.get("PYTHONPATH")
        environment["PYTHONPATH"] = os.pathsep.join(
            part
            for part in (os.fspath(PROJECT_ROOT), current_python_path)
            if part
        )
        return subprocess.run(
            [sys.executable, "-m", "ai_merge_bundle", *arguments],
            cwd=PROJECT_ROOT,
            env=environment,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def build_cli_arguments(
        self,
        output: Path,
        *,
        left: str = "left",
        right: str = "right",
    ) -> list[str]:
        return [
            "--repo",
            os.fspath(self.repo.path),
            "--left",
            left,
            "--right",
            right,
            "--output",
            os.fspath(output),
        ]

    def load_manifest(self, output: Path) -> dict[str, object]:
        with (output / "manifest.json").open(encoding="utf-8") as stream:
            manifest = json.load(stream)
        self.assertIsInstance(manifest, dict)
        return manifest

    def capture_repository_state(self) -> dict[str, object]:
        git_directory = self.repo.path / ".git"
        index_path = git_directory / "index"
        object_files = []
        for path in sorted(
            (path for path in (git_directory / "objects").rglob("*") if path.is_file()),
            key=lambda path: path.as_posix(),
        ):
            object_files.append(
                (
                    path.relative_to(git_directory).as_posix(),
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                )
            )
        return {
            "head": self.repo.rev_parse("HEAD"),
            "refs": self.repo.run("show-ref", "--head").stdout,
            "status": self.repo.run(
                "status", "--porcelain=v1", "--untracked-files=all"
            ).stdout,
            "index_sha256": hashlib.sha256(index_path.read_bytes()).hexdigest(),
            "objects": object_files,
        }

    def assert_complete_bundle_layout(self, output: Path) -> dict[str, object]:
        expected_files = (
            "manifest.json",
            "intent.json",
            "prompt.md",
            "diffs/left.patch",
            "diffs/right.patch",
            "history/left.jsonl",
            "history/right.jsonl",
            "merge/preflight.txt",
        )
        for relative_path in expected_files:
            with self.subTest(artifact=relative_path):
                self.assertTrue((output / relative_path).is_file())

        for side in ("base", "left", "right"):
            with self.subTest(snapshot=side):
                self.assertTrue((output / "snapshots" / side).is_dir())

        for side in ("left", "right"):
            history_path = output / "history" / f"{side}.jsonl"
            records = [
                json.loads(line)
                for line in history_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertGreaterEqual(len(records), 1)
            self.assertTrue(all(isinstance(record, dict) for record in records))

        manifest = self.load_manifest(output)
        expected_top_level_keys = {
            "schema_version",
            "generator",
            "created_at_utc",
            "repository",
            "refs",
            "merge_bases",
            "merge",
            "selection",
            "changes",
            "config",
            "artifacts",
            "exclusions",
            "warnings",
            "intent",
        }
        self.assertTrue(expected_top_level_keys.issubset(manifest))
        self.assertEqual(1, manifest["schema_version"])

        expected_artifact_keys = {
            "intent",
            "prompt",
            "base_to_left_diff",
            "base_to_right_diff",
            "left_history",
            "right_history",
            "merge_preflight",
            "snapshots_root",
        }
        artifacts = manifest["artifacts"]
        self.assertIsInstance(artifacts, dict)
        self.assertTrue(expected_artifact_keys.issubset(artifacts))
        output_root = output.resolve()
        for name in expected_artifact_keys:
            with self.subTest(manifest_artifact=name):
                relative_path = artifacts[name]
                self.assertIsInstance(relative_path, str)
                self.assertFalse(Path(relative_path).is_absolute())
                artifact_path = (output / relative_path).resolve()
                artifact_path.relative_to(output_root)
                self.assertTrue(artifact_path.exists())
        return manifest

    def assert_cli_rejected(
        self,
        result: subprocess.CompletedProcess[str],
        output: Path,
        *expected_terms: str,
    ) -> None:
        self.assertNotEqual(0, result.returncode)
        self.assertFalse(output.exists())
        message = f"{result.stdout}\n{result.stderr}".lower()
        self.assertNotIn("no module named ai_merge_bundle", message)
        self.assertTrue(message.strip())
        self.assertTrue(
            any(term.lower() in message for term in expected_terms),
            f"error did not explain the rejection: {message}",
        )


class BundleSuccessTests(AiMergeBundleTestCase):
    def test_clean_divergence_creates_traceable_bundle_with_fixed_shas(self) -> None:
        revisions = self.make_clean_divergence()
        output = self.root / "bundle"

        self.build(output)

        manifest = self.assert_complete_bundle_layout(output)
        refs = manifest["refs"]
        self.assertIsInstance(refs, dict)
        for side in ("base", "left", "right"):
            with self.subTest(ref=side):
                reference = refs[side]
                self.assertIsInstance(reference, dict)
                self.assertIn("requested", reference)
                self.assertRegex(reference["commit"], OID_PATTERN)
                self.assertRegex(reference["tree"], OID_PATTERN)
                self.assertEqual(revisions[side], reference["commit"])
                self.assertEqual(
                    self.repo.rev_parse(f"{revisions[side]}^{{tree}}"),
                    reference["tree"],
                )
        self.assertEqual("auto", refs["base"]["source"])
        self.assertEqual("left", refs["left"]["requested"])
        self.assertEqual("right", refs["right"]["requested"])

        self.assertEqual(
            "mode=base\n",
            (output / "snapshots" / "base" / "app.txt").read_text(
                encoding="utf-8"
            ),
        )
        self.assertEqual(
            "mode=left\n",
            (output / "snapshots" / "left" / "app.txt").read_text(
                encoding="utf-8"
            ),
        )
        self.assertEqual(
            "region=right\n",
            (output / "snapshots" / "right" / "config.txt").read_text(
                encoding="utf-8"
            ),
        )

        self.repo.checkout("left")
        self.repo.write("app.txt", "mode=after-bundle\n")
        moved_left = self.repo.commit("advance left after bundle")
        self.assertNotEqual(revisions["left"], moved_left)
        self.assertEqual(revisions["left"], self.load_manifest(output)["refs"]["left"]["commit"])
        self.assertEqual(
            "mode=left\n",
            (output / "snapshots" / "left" / "app.txt").read_text(
                encoding="utf-8"
            ),
        )

    def test_conflicted_preflight_is_recorded_without_aborting_bundle(self) -> None:
        self.make_conflicting_divergence()
        output = self.root / "conflicted-bundle"

        self.build(output)

        manifest = self.assert_complete_bundle_layout(output)
        preflight = manifest["merge"]["preflight"]
        self.assertEqual(1, preflight["exit_code"])
        self.assertEqual("conflicted", preflight["status"])
        self.assertEqual("merge/preflight.txt", preflight["artifact"])
        self.assertGreater(
            (output / "merge" / "preflight.txt").stat().st_size,
            0,
        )

    def test_build_does_not_modify_source_repository_state_or_objects(self) -> None:
        self.make_clean_divergence()
        output = self.root / "read-only-source-bundle"
        before = self.capture_repository_state()

        self.build(output)

        after = self.capture_repository_state()
        self.assertEqual(before, after)

    def test_explicit_unique_merge_base_is_accepted_and_recorded(self) -> None:
        revisions = self.make_clean_divergence()
        output = self.root / "explicit-base-bundle"

        self.build(output, base=revisions["base"])

        manifest = self.assert_complete_bundle_layout(output)
        base_ref = manifest["refs"]["base"]
        self.assertEqual("explicit", base_ref["source"])
        self.assertEqual(revisions["base"], base_ref["requested"])
        self.assertEqual(revisions["base"], base_ref["commit"])

    def test_sensitive_dotenv_is_excluded_and_secret_content_is_not_exported(self) -> None:
        self.repo.write("safe.txt", "base\n")
        base = self.repo.commit("base")

        self.repo.checkout_new("left", base)
        self.repo.write("safe.txt", "left\n")
        self.repo.write(".env", "API_TOKEN=do-not-export-this-value\n")
        self.repo.commit("left changes safe file and local environment")

        self.repo.checkout_new("right", base)
        self.repo.write("other.txt", "right\n")
        self.repo.commit("right adds safe file")
        output = self.root / "redacted-bundle"

        self.build(output)

        manifest = self.assert_complete_bundle_layout(output)
        exclusions = manifest["exclusions"]
        self.assertTrue(
            any(
                exclusion.get("path") == ".env" and exclusion.get("reason")
                for exclusion in exclusions
            )
        )
        self.assertFalse(any(path.name == ".env" for path in output.rglob(".env")))
        secret = b"do-not-export-this-value"
        for path in output.rglob("*"):
            if path.is_file():
                with self.subTest(no_secret_in=os.fspath(path.relative_to(output))):
                    self.assertNotIn(secret, path.read_bytes())

    def test_valid_intent_json_is_validated_and_copied(self) -> None:
        self.make_clean_divergence()
        intent = {
            "left": {
                "goal": "Preserve retry behavior",
                "must_preserve": ["Authentication failures are not retried"],
            },
            "right": {
                "goal": "Add cancellation",
                "must_preserve": ["Cancellation prevents another retry"],
            },
            "combined_invariants": ["Cancellation takes precedence over retry"],
        }
        intent_file = self.root / "input-intent.json"
        intent_file.write_text(
            json.dumps(intent, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        output = self.root / "intent-bundle"

        self.build(output, intent_file=intent_file)

        manifest = self.assert_complete_bundle_layout(output)
        with (output / "intent.json").open(encoding="utf-8") as stream:
            self.assertEqual(intent, json.load(stream))
        self.assertEqual("intent.json", manifest["artifacts"]["intent"])


class BundleRejectionTests(AiMergeBundleTestCase):
    def test_existing_output_directory_is_not_overwritten(self) -> None:
        self.make_clean_divergence()
        output = self.root / "existing-bundle"
        output.mkdir()
        marker = output / "keep.txt"
        marker.write_text("preserve me\n", encoding="utf-8", newline="\n")

        result = self.run_cli(*self.build_cli_arguments(output))

        self.assertNotEqual(0, result.returncode)
        self.assertEqual("preserve me\n", marker.read_text(encoding="utf-8"))
        self.assertEqual([marker], list(output.iterdir()))
        message = f"{result.stdout}\n{result.stderr}".lower()
        self.assertNotIn("no module named ai_merge_bundle", message)
        self.assertTrue("exist" in message or "output" in message)

    def test_invalid_ref_is_rejected_without_creating_output(self) -> None:
        self.make_clean_divergence()
        output = self.root / "invalid-ref-bundle"

        result = self.run_cli(
            *self.build_cli_arguments(output, left="missing-left-ref")
        )

        self.assert_cli_rejected(result, output, "ref", "revision", "resolve")

    def test_explicit_base_must_be_an_ancestor_of_both_sides(self) -> None:
        revisions = self.make_clean_divergence()
        output = self.root / "invalid-base-bundle"

        result = self.run_cli(
            *self.build_cli_arguments(output),
            "--base",
            revisions["left"],
        )

        self.assert_cli_rejected(result, output, "ancestor", "merge base", "base")

    def test_explicit_base_must_equal_the_unique_merge_base(self) -> None:
        revisions = self.make_clean_divergence()
        output = self.root / "stale-base-bundle"

        result = self.run_cli(
            *self.build_cli_arguments(output),
            "--base",
            revisions["root"],
        )

        self.assert_cli_rejected(result, output, "merge base", "base")

    def test_multiple_merge_bases_are_rejected_even_with_explicit_base(self) -> None:
        revisions = self.make_criss_cross_divergence()
        output = self.root / "ambiguous-base-bundle"

        result = self.run_cli(
            *self.build_cli_arguments(output),
            "--base",
            revisions["left_tip"],
        )

        self.assert_cli_rejected(result, output, "multiple", "ambiguous", "merge base")

    def test_parent_path_selection_is_rejected(self) -> None:
        self.make_clean_divergence()
        output = self.root / "traversal-bundle"

        result = self.run_cli(
            *self.build_cli_arguments(output),
            "--path",
            "../outside.txt",
        )

        self.assert_cli_rejected(result, output, "path", "travers")

    def test_malformed_intent_json_is_rejected(self) -> None:
        self.make_clean_divergence()
        intent_file = self.root / "malformed-intent.json"
        intent_file.write_text('{"left": ', encoding="utf-8", newline="\n")
        output = self.root / "invalid-intent-bundle"

        result = self.run_cli(
            *self.build_cli_arguments(output),
            "--intent-file",
            os.fspath(intent_file),
        )

        self.assert_cli_rejected(result, output, "intent", "json")


class CliContractTests(unittest.TestCase):
    def test_module_entrypoint_exposes_documented_arguments(self) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "ai_merge_bundle", "--help"],
            cwd=PROJECT_ROOT,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

        self.assertEqual(0, result.returncode, result.stderr)
        for option in ("--repo", "--left", "--right", "--output"):
            with self.subTest(option=option):
                self.assertIn(option, result.stdout)


if __name__ == "__main__":
    unittest.main()
