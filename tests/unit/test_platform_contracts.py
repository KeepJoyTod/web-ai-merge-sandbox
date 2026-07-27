from __future__ import annotations

import json
from pathlib import Path
import unittest

from ai_merge_platform.contracts import (
    CandidateRecord,
    ContractValidationError,
    EvidenceManifest,
    IntentAttestation,
    VerificationReport,
    canonical_json_bytes,
    sha256_hex,
)


BASE_COMMIT = "a" * 40
BASE_TREE = "b" * 40
LEFT_COMMIT = "c" * 40
LEFT_TREE = "d" * 40
RIGHT_COMMIT = "e" * 40
RIGHT_TREE = "f" * 40
CLAIMED_TREE = "1" * 40
OBSERVED_TREE = "2" * 40
POLICY_DIGEST = "3" * 64
INTENT_DIGEST = "4" * 64
EVIDENCE_DIGEST = "5" * 64
PATCH = "diff --git a/a.txt b/a.txt\n"
PATCH_DIGEST = "28d2fe6514452e7bc985473bbc9e077098788e4bdb34a4120b294c17e056a3aa"


def revisions() -> dict[str, dict[str, str]]:
    return {
        "base": {"commit": BASE_COMMIT, "tree": BASE_TREE},
        "left": {"commit": LEFT_COMMIT, "tree": LEFT_TREE},
        "right": {"commit": RIGHT_COMMIT, "tree": RIGHT_TREE},
    }


def manifest_payload() -> dict[str, object]:
    return {
        "schema_version": "v1",
        "repository_identity": "octo-org/example",
        "git_object_format": "sha1",
        "git_version": "2.45.0",
        **revisions(),
        "policy_digest": POLICY_DIGEST,
        "intent_digest": INTENT_DIGEST,
    }


def intent_payload() -> dict[str, object]:
    return {
        "schema_version": "v2",
        "repository_identity": "octo-org/example",
        "artifact_digest": "6" * 64,
        "producer_id": "trusted-evidence-collector",
        "run_id": "run-20260723-0001",
        **revisions(),
        "intent_digest": INTENT_DIGEST,
        "policy_digest": POLICY_DIGEST,
        "trusted_approval_source": "github-codeowners",
        "owner_attestations": {
            "left": {"owner_id": "team-left", "attested_at": "2026-07-23T00:00:00Z"},
            "right": {"owner_id": "team-right", "attested_at": "2026-07-23T00:00:00Z"},
        },
        "issued_at": "2026-07-23T00:00:00Z",
        "expires_at": "2026-07-24T00:00:00Z",
    }


def candidate_payload(decision: str = "candidate") -> dict[str, object]:
    payload: dict[str, object] = {
        "schema_version": "v1",
        "decision": decision,
        **revisions(),
        "evidence_manifest_digest": EVIDENCE_DIGEST,
        "intent_digest": INTENT_DIGEST,
        "policy_digest": POLICY_DIGEST,
    }
    if decision == "candidate":
        payload.update(
            {
                "preimage_tree": LEFT_TREE,
                "claimed_result_tree": CLAIMED_TREE,
                "patch_format": "unified-diff",
                "patch": PATCH,
                "patch_sha256": PATCH_DIGEST,
            }
        )
    else:
        payload.update({"reason_code": "needs_owner"})
    return payload


def verification_payload() -> dict[str, object]:
    return {
        "schema_version": "v1",
        "candidate_digest": EVIDENCE_DIGEST,
        "claimed_result_tree": CLAIMED_TREE,
        "observed_result_tree": OBSERVED_TREE,
        "patch_sha256": PATCH_DIGEST,
        "status": "success",
        "trusted_producer": "isolated-verifier",
    }


class CanonicalJsonContractTests(unittest.TestCase):
    def test_canonical_json_and_sha256_are_order_independent(self) -> None:
        left = {"nested": {"b": 2, "a": 1}, "a": 1}
        right = {"a": 1, "nested": {"a": 1, "b": 2}}

        expected_bytes = b'{"a":1,"nested":{"a":1,"b":2}}'
        expected_digest = "500ce7269bf1365595ebdd2220e39e8f4a122a0765d45c0691985b952953874f"

        self.assertEqual(canonical_json_bytes(left), expected_bytes)
        self.assertEqual(canonical_json_bytes(right), expected_bytes)
        self.assertEqual(sha256_hex(expected_bytes), expected_digest)


class EvidenceManifestContractTests(unittest.TestCase):
    def test_accepts_versioned_three_way_identity_and_required_digests(self) -> None:
        manifest = EvidenceManifest.from_dict(manifest_payload())

        self.assertEqual(manifest.schema_version, "v1")
        self.assertEqual(manifest.base.commit, BASE_COMMIT)
        self.assertEqual(manifest.left.tree, LEFT_TREE)
        self.assertEqual(manifest.right.commit, RIGHT_COMMIT)
        self.assertEqual(manifest.policy_digest, POLICY_DIGEST)
        self.assertEqual(manifest.intent_digest, INTENT_DIGEST)

    def test_rejects_malformed_three_way_identity_or_digest(self) -> None:
        malformed_tree = manifest_payload()
        malformed_tree["left"] = {"commit": LEFT_COMMIT, "tree": "not-an-oid"}
        missing_policy_digest = manifest_payload()
        missing_policy_digest.pop("policy_digest")

        with self.assertRaises(ContractValidationError):
            EvidenceManifest.from_dict(malformed_tree)
        with self.assertRaises(ContractValidationError):
            EvidenceManifest.from_dict(missing_policy_digest)


class IntentAttestationContractTests(unittest.TestCase):
    def test_accepts_nonexpired_attestations_for_all_three_revisions_and_both_owners(self) -> None:
        attestation = IntentAttestation.from_dict(
            intent_payload(), now="2026-07-23T12:00:00Z"
        )

        self.assertEqual(attestation.base.tree, BASE_TREE)
        self.assertEqual(attestation.left.commit, LEFT_COMMIT)
        self.assertEqual(attestation.right.tree, RIGHT_TREE)
        self.assertEqual(attestation.owner_attestations["left"].owner_id, "team-left")
        self.assertEqual(attestation.owner_attestations["right"].owner_id, "team-right")

    def test_rejects_missing_owner_or_expired_attestation(self) -> None:
        missing_right_owner = intent_payload()
        missing_right_owner["owner_attestations"] = {
            "left": {"owner_id": "team-left", "attested_at": "2026-07-23T00:00:00Z"}
        }
        expired = intent_payload()
        expired["expires_at"] = "2026-07-23T11:59:59Z"

        with self.assertRaises(ContractValidationError):
            IntentAttestation.from_dict(missing_right_owner, now="2026-07-23T12:00:00Z")
        with self.assertRaises(ContractValidationError):
            IntentAttestation.from_dict(expired, now="2026-07-23T12:00:00Z")

    def test_rejects_owner_attestation_outside_issue_and_current_time(self) -> None:
        before_issue = intent_payload()
        before_issue["owner_attestations"]["left"]["attested_at"] = (
            "2026-07-22T23:59:59Z"
        )
        in_future = intent_payload()
        in_future["owner_attestations"]["right"]["attested_at"] = (
            "2026-07-23T12:00:01Z"
        )

        for payload in (before_issue, in_future):
            with self.assertRaises(ContractValidationError):
                IntentAttestation.from_dict(payload, now="2026-07-23T12:00:00Z")


class CandidateRecordContractTests(unittest.TestCase):
    def test_accepts_only_candidate_or_abstain(self) -> None:
        candidate = CandidateRecord.from_dict(candidate_payload("candidate"))
        abstention = CandidateRecord.from_dict(candidate_payload("abstain"))

        self.assertEqual(candidate.decision, "candidate")
        self.assertEqual(abstention.decision, "abstain")

        invalid = candidate_payload("needs_owner")
        with self.assertRaises(ContractValidationError):
            CandidateRecord.from_dict(invalid)

    def test_candidate_validates_preimage_and_patch_digest_but_treats_claim_as_non_authoritative(self) -> None:
        candidate = CandidateRecord.from_dict(candidate_payload())

        self.assertEqual(candidate.preimage_tree, LEFT_TREE)
        self.assertEqual(candidate.claimed_result_tree, CLAIMED_TREE)
        self.assertFalse(hasattr(candidate, "observed_result_tree"))

        wrong_patch_digest = candidate_payload()
        wrong_patch_digest["patch_sha256"] = "0" * 64
        model_supplied_observed_tree = candidate_payload()
        model_supplied_observed_tree["observed_result_tree"] = OBSERVED_TREE

        with self.assertRaises(ContractValidationError):
            CandidateRecord.from_dict(wrong_patch_digest)
        with self.assertRaises(ContractValidationError):
            CandidateRecord.from_dict(model_supplied_observed_tree)


class VerificationReportContractTests(unittest.TestCase):
    def test_requires_observed_result_tree_from_verifier(self) -> None:
        report = VerificationReport.from_dict(verification_payload())
        self.assertEqual(report.observed_result_tree, OBSERVED_TREE)

        missing_observed_tree = verification_payload()
        missing_observed_tree.pop("observed_result_tree")
        with self.assertRaises(ContractValidationError):
            VerificationReport.from_dict(missing_observed_tree)


class GovernanceTemplateContractTests(unittest.TestCase):
    def test_advisory_static_checks_cannot_be_required_production_gates(self) -> None:
        root = Path(__file__).resolve().parents[2]
        payload = json.loads(
            (root / "docs/contracts/ai-merge-github-governance.template.json").read_text(
                encoding="utf-8"
            )
        )

        self.assertEqual([], payload["required_checks"])
        self.assertIn(
            "AI Merge Shadow Static / Shadow static evidence validation",
            payload["advisory_checks"],
        )
        self.assertIn(
            "AI Merge Final SHA Static / Final SHA static revalidation",
            payload["advisory_checks"],
        )
        self.assertIsNone(payload["required_workflow"]["path"])
        self.assertIsNone(payload["required_workflow"]["workflow_id"])
        self.assertIsNone(payload["production_gate"]["check_context"])
        self.assertFalse(payload["production_gate"]["covers_pull_request"])
        self.assertFalse(payload["production_gate"]["covers_merge_group"])
        self.assertFalse(
            payload["production_gate"]["verifies_receipt_and_report_digest"]
        )


if __name__ == "__main__":
    unittest.main()
