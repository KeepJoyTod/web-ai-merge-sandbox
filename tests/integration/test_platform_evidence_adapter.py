from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from ai_merge_bundle.builder import BuildOptions, build_bundle
from ai_merge_platform.contracts import Revision
from ai_merge_platform.evidence import (
    BundleAdaptationError,
    TrustedBundleBinding,
    adapt_v1_bundle,
)


POLICY_DIGEST = "3" * 64


class RepositoryFixture:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.mkdir(parents=True)
        self.run("init", "--initial-branch=main")
        self.run("config", "user.name", "Evidence Adapter Tests")
        self.run("config", "user.email", "tests@example.invalid")
        self.run("config", "commit.gpgsign", "false")

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", os.fspath(self.path), *args],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def write(self, name: str, content: str) -> None:
        target = self.path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")

    def commit(self, message: str) -> str:
        self.run("add", "--all")
        self.run("commit", "-m", message)
        return self.run("rev-parse", "HEAD").stdout.strip()


class EvidenceAdapterIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.repository = RepositoryFixture(self.root / "repository")
        self.revisions = self._make_divergence()
        self.bundle = self.root / "bundle"
        build_bundle(
            BuildOptions(
                repo=self.repository.path,
                left="left",
                right="right",
                output=self.bundle,
            )
        )
        self.binding = TrustedBundleBinding(
            repository_identity="example-org/merge-fixture",
            policy_digest=POLICY_DIGEST,
            base=Revision(
                commit=self.revisions["base"],
                tree=self._tree(self.revisions["base"]),
            ),
            left=Revision(
                commit=self.revisions["left"],
                tree=self._tree(self.revisions["left"]),
            ),
            right=Revision(
                commit=self.revisions["right"],
                tree=self._tree(self.revisions["right"]),
            ),
        )

    def _make_divergence(self) -> dict[str, str]:
        self.repository.write("shared.txt", "base\n")
        base = self.repository.commit("base")
        self.repository.run("checkout", "-b", "left", base)
        self.repository.write("left.txt", "left\n")
        left = self.repository.commit("left")
        self.repository.run("checkout", "-b", "right", base)
        self.repository.write("right.txt", "right\n")
        right = self.repository.commit("right")
        return {"base": base, "left": left, "right": right}

    def _tree(self, revision: str) -> str:
        return self.repository.run("rev-parse", f"{revision}^{{tree}}").stdout.strip()

    def test_adapts_a_verified_v1_bundle_as_analysis_only_without_local_path(self) -> None:
        adapted = adapt_v1_bundle(self.bundle, binding=self.binding)

        self.assertEqual(self.binding.base, adapted.manifest.base)
        self.assertEqual(self.binding.left, adapted.manifest.left)
        self.assertEqual(self.binding.right, adapted.manifest.right)
        self.assertFalse(adapted.candidate_eligible)
        self.assertTrue(adapted.source_must_abstain)
        self.assertIn("DEPENDENCY_CONTEXT_MISSING", adapted.abstain_reason_codes)
        self.assertIn("PROVENANCE_MISSING", adapted.abstain_reason_codes)
        self.assertNotIn(os.fspath(self.bundle.resolve()), repr(adapted))

    def test_rejects_an_artifact_tampered_after_the_bundle_hash_was_recorded(self) -> None:
        artifact = self.bundle / "diffs" / "left.patch"
        artifact.write_text("tampered\n", encoding="utf-8", newline="\n")

        with self.assertRaisesRegex(BundleAdaptationError, "integrity"):
            adapt_v1_bundle(self.bundle, binding=self.binding)

    def test_rejects_a_trusted_three_way_binding_that_does_not_match_the_bundle(self) -> None:
        mismatched = TrustedBundleBinding(
            repository_identity=self.binding.repository_identity,
            policy_digest=self.binding.policy_digest,
            base=self.binding.base,
            left=Revision(commit=self.binding.left.commit, tree="0" * 40),
            right=self.binding.right,
        )

        with self.assertRaisesRegex(BundleAdaptationError, "left"):
            adapt_v1_bundle(self.bundle, binding=mismatched)

    def test_rejects_v1_manifest_that_claims_candidate_output_is_allowed(self) -> None:
        manifest_path = self.bundle / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["ai_contract"]["must_abstain"] = False
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )

        with self.assertRaisesRegex(BundleAdaptationError, "must_abstain"):
            adapt_v1_bundle(self.bundle, binding=self.binding)

    def test_rejects_a_manifest_digest_that_differs_from_the_trusted_handoff(self) -> None:
        bad_digest = "0" * 64
        binding = TrustedBundleBinding(
            repository_identity=self.binding.repository_identity,
            policy_digest=self.binding.policy_digest,
            base=self.binding.base,
            left=self.binding.left,
            right=self.binding.right,
            manifest_digest=bad_digest,
        )

        with self.assertRaisesRegex(BundleAdaptationError, "manifest digest"):
            adapt_v1_bundle(self.bundle, binding=binding)


if __name__ == "__main__":
    unittest.main()
