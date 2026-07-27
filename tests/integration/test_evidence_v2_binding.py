"""RED integration contracts for proposal-time Evidence v2 trust binding."""

from __future__ import annotations

from dataclasses import replace
import json
import unittest

from ai_merge_platform.contracts import (
    EvidenceManifest,
    IntentAttestation,
    Revision,
    canonical_json_bytes,
    sha256_hex,
)
from ai_merge_platform.eligibility import CandidateEligibilityDecision
from ai_merge_platform.model.contracts import ProposalContext
from ai_merge_platform.model.prompt import build_prompt
from ai_merge_platform.model.service import propose


BASE = Revision(commit="a" * 40, tree="b" * 40)
LEFT = Revision(commit="c" * 40, tree="d" * 40)
RIGHT = Revision(commit="e" * 40, tree="f" * 40)
INTENT_DIGEST = "3" * 64
POLICY_DIGEST = "4" * 64
PROVIDER_FINGERPRINT = "5" * 64
PRODUCER_ID = "trusted-evidence-collector"
RUN_ID = "run-20260724-0001"
APPROVAL_SOURCE = "github-codeowners"
LEFT_OWNER_ID = "team-left"
RIGHT_OWNER_ID = "team-right"
LEFT_ATTESTED_AT = "2026-07-24T08:00:00Z"
RIGHT_ATTESTED_AT = "2026-07-24T08:05:00Z"
NOW = "2026-07-24T12:00:00Z"
PATCH = (
    "diff --git a/docs/example.txt b/docs/example.txt\n"
    "index 1111111..2222222 100644\n"
    "--- a/docs/example.txt\n"
    "+++ b/docs/example.txt\n"
    "@@ -1 +1 @@\n"
    "-old\n"
    "+new\n"
)


class FakeTransport:
    def __init__(self) -> None:
        self.calls = 0

    def request(self, *, prompt: str, provider_config_fingerprint: str) -> str:
        self.calls += 1
        return json.dumps(
            {
                "decision": "candidate",
                "patch_format": "unified-diff",
                "patch": PATCH,
            },
            separators=(",", ":"),
        )


def manifest() -> EvidenceManifest:
    return EvidenceManifest.from_dict(
        {
            "schema_version": "v1",
            "repository_identity": "octo-org/example",
            "git_object_format": "sha1",
            "git_version": "2.45.0",
            "base": {"commit": BASE.commit, "tree": BASE.tree},
            "left": {"commit": LEFT.commit, "tree": LEFT.tree},
            "right": {"commit": RIGHT.commit, "tree": RIGHT.tree},
            "policy_digest": POLICY_DIGEST,
            "intent_digest": INTENT_DIGEST,
        }
    )


def attestation(
    *,
    artifact_digest: str | None = None,
    producer_id: str = PRODUCER_ID,
    run_id: str = RUN_ID,
    approval_source: str = APPROVAL_SOURCE,
    left_owner_id: str = LEFT_OWNER_ID,
    right_owner_id: str = RIGHT_OWNER_ID,
    left_attested_at: str = LEFT_ATTESTED_AT,
    right_attested_at: str = RIGHT_ATTESTED_AT,
) -> IntentAttestation:
    return IntentAttestation.from_dict(
        {
            "schema_version": "v2",
            "repository_identity": "octo-org/example",
            "artifact_digest": artifact_digest or artifact_manifest()["artifact_digest"],
            "producer_id": producer_id,
            "run_id": run_id,
            "base": {"commit": BASE.commit, "tree": BASE.tree},
            "left": {"commit": LEFT.commit, "tree": LEFT.tree},
            "right": {"commit": RIGHT.commit, "tree": RIGHT.tree},
            "intent_digest": INTENT_DIGEST,
            "policy_digest": POLICY_DIGEST,
            "trusted_approval_source": approval_source,
            "owner_attestations": {
                "left": {
                    "owner_id": left_owner_id,
                    "attested_at": left_attested_at,
                },
                "right": {
                    "owner_id": right_owner_id,
                    "attested_at": right_attested_at,
                },
            },
            "issued_at": "2026-07-24T08:00:00Z",
            "expires_at": "2026-07-25T00:00:00Z",
        },
        now=NOW,
    )


def evidence_manifest_digest(value: EvidenceManifest) -> str:
    return sha256_hex(
        canonical_json_bytes(
            {
                "schema_version": value.schema_version,
                "repository_identity": value.repository_identity,
                "git_object_format": value.git_object_format,
                "git_version": value.git_version,
                "base": {"commit": value.base.commit, "tree": value.base.tree},
                "left": {"commit": value.left.commit, "tree": value.left.tree},
                "right": {"commit": value.right.commit, "tree": value.right.tree},
                "policy_digest": value.policy_digest,
                "intent_digest": value.intent_digest,
            }
        )
    )


def artifact_manifest() -> dict[str, object]:
    payload: dict[str, object] = {
        "schema_version": 2,
        "git_object_format": "sha1",
        "git_version": "2.45.0",
        "base": {"commit": BASE.commit, "tree": BASE.tree},
        "left": {"commit": LEFT.commit, "tree": LEFT.tree},
        "right": {"commit": RIGHT.commit, "tree": RIGHT.tree},
        "path_closure": ["docs/example.txt"],
        "changed_path_count": 1,
        "out_of_scope_changed_path_count": 0,
        "scope_completeness": "complete",
        "artifact_integrity": {
            "diffs/left.patch": {"sha256": "6" * 64, "size_bytes": 1}
        },
    }
    payload["artifact_digest"] = sha256_hex(canonical_json_bytes(payload))
    return payload


def safe_context(**overrides: object) -> ProposalContext:
    evidence = manifest()
    evidence_digest = evidence_manifest_digest(evidence)
    artifact = artifact_manifest()
    artifact_digest = artifact["artifact_digest"]
    values: dict[str, object] = {
        "base": BASE,
        "left": LEFT,
        "right": RIGHT,
        "evidence_manifest": evidence,
        "intent_attestation": attestation(artifact_digest=artifact_digest),
        "evidence_artifact_manifest": artifact,
        "evidence_manifest_digest": evidence_digest,
        "trusted_evidence_manifest_digest": evidence_digest,
        "evidence_artifact_digest": artifact_digest,
        "trusted_evidence_artifact_digest": artifact_digest,
        "evidence_producer_id": PRODUCER_ID,
        "trusted_evidence_producer_id": PRODUCER_ID,
        "evidence_run_id": RUN_ID,
        "trusted_evidence_run_id": RUN_ID,
        "trusted_approval_source": APPROVAL_SOURCE,
        "trusted_left_owner_id": LEFT_OWNER_ID,
        "trusted_right_owner_id": RIGHT_OWNER_ID,
        "trusted_left_owner_attested_at": LEFT_ATTESTED_AT,
        "trusted_right_owner_attested_at": RIGHT_ATTESTED_AT,
        "intent_digest": INTENT_DIGEST,
        "policy_digest": POLICY_DIGEST,
        "eligibility": CandidateEligibilityDecision(eligible=True, reason_codes=()),
        "path_closure": ("docs/example.txt",),
        "prompt_digest": "0" * 64,
        "provider_config_fingerprint": PROVIDER_FINGERPRINT,
        "unresolved_unknowns": (),
        "max_model_response_bytes": 16_384,
    }
    values.update(overrides)
    context = ProposalContext(**values)
    return replace(
        context,
        prompt_digest=sha256_hex(build_prompt(context).encode("utf-8")),
    )


class EvidenceV2ProposalBindingIntegrationTests(unittest.TestCase):
    def test_complete_trusted_binding_calls_transport_once(self) -> None:
        transport = FakeTransport()

        result = propose(safe_context(), transport=transport, now=NOW)

        self.assertEqual("candidate", result.decision)
        self.assertEqual(1, transport.calls)

    def test_any_binding_mismatch_abstains_without_transport(self) -> None:
        other_revision = Revision(commit="7" * 40, tree="8" * 40)
        expired = replace(attestation(), expires_at="2026-07-24T11:59:59Z")
        tampered_artifact = artifact_manifest()
        tampered_artifact["git_version"] = "git version tampered"
        semantic_artifact = artifact_manifest()
        semantic_artifact["git_object_format"] = "sha256"
        semantic_artifact["artifact_digest"] = sha256_hex(
            canonical_json_bytes(
                {
                    key: value
                    for key, value in semantic_artifact.items()
                    if key != "artifact_digest"
                }
            )
        )
        bad_integrity = artifact_manifest()
        bad_integrity["artifact_integrity"] = "invalid"
        bad_integrity["artifact_digest"] = sha256_hex(
            canonical_json_bytes(
                {
                    key: value
                    for key, value in bad_integrity.items()
                    if key != "artifact_digest"
                }
            )
        )
        valid_attestation = attestation()
        cases = {
            "artifact_digest": {"evidence_artifact_digest": "9" * 64},
            "artifact_manifest": {"evidence_artifact_manifest": tampered_artifact},
            "artifact_semantics": {"evidence_artifact_manifest": semantic_artifact},
            "artifact_integrity": {"evidence_artifact_manifest": bad_integrity},
            "artifact_attestation": {
                "intent_attestation": attestation(artifact_digest="9" * 64)
            },
            "producer_id": {"evidence_producer_id": "other-producer"},
            "producer_attestation": {
                "intent_attestation": attestation(producer_id="other-producer")
            },
            "run_id": {"evidence_run_id": "other-run"},
            "run_attestation": {
                "intent_attestation": attestation(run_id="other-run")
            },
            "approval_source": {
                "intent_attestation": attestation(approval_source="manual-form")
            },
            "left_owner_id": {
                "intent_attestation": attestation(left_owner_id="other-left-owner")
            },
            "right_owner_id": {
                "intent_attestation": attestation(right_owner_id="other-right-owner")
            },
            "left_owner_attested_at": {
                "intent_attestation": attestation(
                    left_attested_at="2026-07-24T08:01:00Z"
                )
            },
            "right_owner_attested_at": {
                "intent_attestation": attestation(
                    right_attested_at="2026-07-24T08:06:00Z"
                )
            },
            "base": {"base": other_revision},
            "left": {"left": other_revision},
            "right": {"right": other_revision},
            "policy": {"policy_digest": "9" * 64},
            "intent": {"intent_digest": "9" * 64},
            "expired": {"intent_attestation": expired},
            "invalid_attestation_shape": {
                "intent_attestation": replace(
                    attestation(), schema_version="bad", owner_attestations={}
                )
            },
            "invalid_owner_object": {
                "intent_attestation": replace(
                    valid_attestation,
                    owner_attestations={
                        "left": object(),
                        "right": valid_attestation.owner_attestations["right"],
                    },
                )
            },
            "unresolved": {"unresolved_unknowns": ("owner intent ambiguity",)},
        }

        for name, overrides in cases.items():
            with self.subTest(name=name):
                transport = FakeTransport()

                result = propose(
                    safe_context(**overrides),
                    transport=transport,
                    now=NOW,
                )

                self.assertEqual("abstain", result.decision)
                self.assertTrue(result.reason_code)
                self.assertEqual(0, transport.calls)


if __name__ == "__main__":
    unittest.main()
