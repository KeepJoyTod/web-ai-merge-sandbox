"""Integration contract tests for the trusted Evidence v2 adapter."""

from __future__ import annotations

import copy
import hashlib
import unittest

from ai_merge_platform.contracts import Revision, canonical_json_bytes
from ai_merge_platform.evidence_v2 import (
    TrustedEvidenceV2Binding,
    V2EvidenceError,
    adapt_v2_evidence,
)


POLICY_DIGEST = "3" * 64
REPOSITORY_IDENTITY = "example-org/merge-fixture"
PRODUCER_ID = "trusted-evidence-collector"
RUN_ID = "run-20260723-0001"


class EvidenceV2AdapterIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.revisions = {
            "base": Revision(commit="1" * 40, tree="a" * 40),
            "left": Revision(commit="2" * 40, tree="b" * 40),
            "right": Revision(commit="4" * 40, tree="c" * 40),
        }
        self.intent = {
            "left": {"goal": "preserve retry behavior"},
            "right": {"goal": "add cancellation"},
            "combined_invariants": ["cancellation wins"],
        }
        self.manifest = self._manifest(self.intent)
        self.binding = TrustedEvidenceV2Binding(
            repository_identity=REPOSITORY_IDENTITY,
            policy_digest=POLICY_DIGEST,
            base=self.revisions["base"],
            left=self.revisions["left"],
            right=self.revisions["right"],
            producer_id=PRODUCER_ID,
            run_id=RUN_ID,
            manifest_digest=self._digest(self.manifest),
        )

    def test_complete_trusted_evidence_is_candidate_eligible(self) -> None:
        adapted = adapt_v2_evidence(self.manifest, self.intent, binding=self.binding)

        self.assertEqual(adapted.manifest.base, self.revisions["base"])
        self.assertEqual(adapted.manifest.left, self.revisions["left"])
        self.assertEqual(adapted.manifest.right, self.revisions["right"])
        self.assertEqual(adapted.manifest_digest, self.binding.manifest_digest)
        self.assertEqual(adapted.intent_digest, self._digest(self.intent))
        self.assertEqual(adapted.path_closure, ("src/retry.py", "src/cancel.py"))
        self.assertTrue(adapted.eligibility.eligible)
        self.assertTrue(adapted.provenance_verified)

    def test_rejects_manifest_binding_producer_and_intent_digest_mismatch(self) -> None:
        mismatched_manifest = copy.deepcopy(self.manifest)
        mismatched_manifest["git_version"] = "2.47.0"

        mismatched_producer = copy.deepcopy(self.manifest)
        mismatched_producer["producer"]["id"] = "untrusted-producer"

        mismatched_intent = copy.deepcopy(self.manifest)
        mismatched_intent["intent_digest"] = "0" * 64

        for manifest, intent, binding in (
            (mismatched_manifest, self.intent, self.binding),
            (mismatched_producer, self.intent, self._binding_for(mismatched_producer)),
            (mismatched_intent, self.intent, self._binding_for(mismatched_intent)),
        ):
            with self.subTest(manifest=manifest):
                with self.assertRaises(V2EvidenceError):
                    adapt_v2_evidence(manifest, intent, binding=binding)

    def test_partial_or_unknown_eligibility_is_ineligible_without_rejecting_evidence(self) -> None:
        for field, state in (
            ("dependency_context", "partial"),
            ("scope_completeness", "unknown"),
        ):
            manifest = copy.deepcopy(self.manifest)
            manifest["eligibility"][field] = state
            binding = self._binding_for(manifest)

            with self.subTest(field=field, state=state):
                adapted = adapt_v2_evidence(manifest, self.intent, binding=binding)
                self.assertFalse(adapted.eligibility.eligible)
                self.assertTrue(adapted.provenance_verified)

    def test_rejects_unknown_fields_paths_that_escape_and_invalid_manifest_shape(self) -> None:
        unknown_field = copy.deepcopy(self.manifest)
        unknown_field["unexpected"] = True

        escaping_path = copy.deepcopy(self.manifest)
        escaping_path["path_closure"] = ["src/retry.py", "../secret.txt"]

        wrong_schema = copy.deepcopy(self.manifest)
        wrong_schema["schema_version"] = 1

        missing_required_field = copy.deepcopy(self.manifest)
        del missing_required_field["git_version"]

        for manifest in (
            unknown_field,
            escaping_path,
            wrong_schema,
            missing_required_field,
        ):
            with self.subTest(manifest=manifest):
                with self.assertRaises(V2EvidenceError):
                    adapt_v2_evidence(manifest, self.intent, binding=self._binding_for(manifest))

    def _manifest(self, intent: dict[str, object]) -> dict[str, object]:
        return {
            "schema_version": 2,
            "repository_identity": REPOSITORY_IDENTITY,
            "git_object_format": "sha1",
            "git_version": "2.46.0",
            "base": self._revision_payload("base"),
            "left": self._revision_payload("left"),
            "right": self._revision_payload("right"),
            "policy_digest": POLICY_DIGEST,
            "intent_digest": self._digest(intent),
            "producer": {"id": PRODUCER_ID, "run_id": RUN_ID},
            "path_closure": ["src/retry.py", "src/cancel.py"],
            "eligibility": {
                "dependency_context": "complete",
                "scope_completeness": "complete",
                "custom_merge_driver": "absent",
                "history": "complete",
                "content": "complete",
                "preflight_status": "clean",
                "preflight_provenance": "trusted_isolated_ort",
            },
        }

    def _binding_for(
        self, manifest: dict[str, object]
    ) -> TrustedEvidenceV2Binding:
        return TrustedEvidenceV2Binding(
            repository_identity=REPOSITORY_IDENTITY,
            policy_digest=POLICY_DIGEST,
            base=self.revisions["base"],
            left=self.revisions["left"],
            right=self.revisions["right"],
            producer_id=PRODUCER_ID,
            run_id=RUN_ID,
            manifest_digest=self._digest(manifest),
        )

    def _revision_payload(self, side: str) -> dict[str, str]:
        revision = self.revisions[side]
        return {"commit": revision.commit, "tree": revision.tree}

    @staticmethod
    def _digest(payload: object) -> str:
        return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


if __name__ == "__main__":
    unittest.main()
