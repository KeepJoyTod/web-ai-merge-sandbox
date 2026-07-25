"""Behavioral tests for the local, fail-closed model proposal seam.

The transport here is a fake.  These tests must remain independent of real
HTTP, credentials, GitHub state, or model providers.
"""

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
INTENT_DIGEST = "4" * 64
POLICY_DIGEST = "3" * 64
PROVIDER_FINGERPRINT = "6" * 64
NOW = "2026-07-23T12:00:00Z"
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
    """A transport seam that can return text or raise a local exception."""

    def __init__(self, outcome: str | BaseException) -> None:
        self.outcome = outcome
        self.calls: list[dict[str, str]] = []

    def request(self, *, prompt: str, provider_config_fingerprint: str) -> str:
        self.calls.append(
            {
                "prompt": prompt,
                "provider_config_fingerprint": provider_config_fingerprint,
            }
        )
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def _manifest() -> EvidenceManifest:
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


def _attestation(*, artifact_digest: str | None = None) -> IntentAttestation:
    return IntentAttestation.from_dict(
        {
            "schema_version": "v2",
            "repository_identity": "octo-org/example",
            "artifact_digest": artifact_digest or _artifact_manifest()["artifact_digest"],
            "producer_id": "trusted-evidence-collector",
            "run_id": "run-20260723-0001",
            "base": {"commit": BASE.commit, "tree": BASE.tree},
            "left": {"commit": LEFT.commit, "tree": LEFT.tree},
            "right": {"commit": RIGHT.commit, "tree": RIGHT.tree},
            "intent_digest": INTENT_DIGEST,
            "policy_digest": POLICY_DIGEST,
            "trusted_approval_source": "github-codeowners",
            "owner_attestations": {
                "left": {"owner_id": "team-left", "attested_at": "2026-07-23T00:00:00Z"},
                "right": {"owner_id": "team-right", "attested_at": "2026-07-23T00:00:00Z"},
            },
            "issued_at": "2026-07-23T00:00:00Z",
            "expires_at": "2026-07-24T00:00:00Z",
        },
        now=NOW,
    )


def _evidence_digest(manifest: EvidenceManifest) -> str:
    return sha256_hex(
        canonical_json_bytes(
            {
                "schema_version": manifest.schema_version,
                "repository_identity": manifest.repository_identity,
                "git_object_format": manifest.git_object_format,
                "git_version": manifest.git_version,
                "base": {"commit": manifest.base.commit, "tree": manifest.base.tree},
                "left": {"commit": manifest.left.commit, "tree": manifest.left.tree},
                "right": {"commit": manifest.right.commit, "tree": manifest.right.tree},
                "policy_digest": manifest.policy_digest,
                "intent_digest": manifest.intent_digest,
            }
        )
    )


def _artifact_manifest() -> dict[str, object]:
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
            "diffs/left.patch": {"sha256": "7" * 64, "size_bytes": 1}
        },
    }
    payload["artifact_digest"] = sha256_hex(canonical_json_bytes(payload))
    return payload


def safe_context(**overrides: object) -> ProposalContext:
    evidence_manifest = _manifest()
    evidence_digest = _evidence_digest(evidence_manifest)
    artifact_manifest = _artifact_manifest()
    artifact_digest = artifact_manifest["artifact_digest"]
    values: dict[str, object] = {
        "base": BASE,
        "left": LEFT,
        "right": RIGHT,
        "evidence_manifest": evidence_manifest,
        "intent_attestation": _attestation(artifact_digest=artifact_digest),
        "evidence_artifact_manifest": artifact_manifest,
        "evidence_manifest_digest": evidence_digest,
        "trusted_evidence_manifest_digest": evidence_digest,
        "evidence_artifact_digest": artifact_digest,
        "trusted_evidence_artifact_digest": artifact_digest,
        "evidence_producer_id": "trusted-evidence-collector",
        "trusted_evidence_producer_id": "trusted-evidence-collector",
        "evidence_run_id": "run-20260723-0001",
        "trusted_evidence_run_id": "run-20260723-0001",
        "trusted_approval_source": "github-codeowners",
        "trusted_left_owner_id": "team-left",
        "trusted_right_owner_id": "team-right",
        "trusted_left_owner_attested_at": "2026-07-23T00:00:00Z",
        "trusted_right_owner_attested_at": "2026-07-23T00:00:00Z",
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


def candidate_response() -> str:
    return json.dumps(
        {
            "decision": "candidate",
            "patch_format": "unified-diff",
            "patch": PATCH,
        },
        separators=(",", ":"),
    )


class ModelProposalServiceTests(unittest.TestCase):
    def test_eligible_bound_context_returns_candidate_from_fake_transport(self) -> None:
        transport = FakeTransport(candidate_response())

        result = propose(safe_context(), transport=transport, now=NOW)

        self.assertEqual(result.decision, "candidate")
        self.assertEqual(result.base, BASE)
        self.assertEqual(result.left, LEFT)
        self.assertEqual(result.right, RIGHT)
        self.assertEqual(result.evidence_manifest_digest, _evidence_digest(_manifest()))
        self.assertEqual(result.intent_digest, INTENT_DIGEST)
        self.assertEqual(result.policy_digest, POLICY_DIGEST)
        self.assertEqual(result.preimage_tree, LEFT.tree)
        self.assertEqual(result.patch, PATCH)
        self.assertEqual(result.patch_sha256, sha256_hex(PATCH.encode("utf-8")))
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(
            transport.calls[0]["provider_config_fingerprint"], PROVIDER_FINGERPRINT
        )

    def test_local_preconditions_abstain_without_calling_transport(self) -> None:
        cases = {
            "ineligible": {"eligibility": CandidateEligibilityDecision(False, ())},
            "base_mismatch": {"base": Revision(commit="7" * 40, tree="8" * 40)},
            "left_mismatch": {"left": Revision(commit="7" * 40, tree="8" * 40)},
            "right_mismatch": {"right": Revision(commit="7" * 40, tree="8" * 40)},
            "evidence_digest_mismatch": {
                "evidence_manifest_digest": "7" * 64,
                "trusted_evidence_manifest_digest": _evidence_digest(_manifest()),
            },
            "intent_digest_mismatch": {"intent_digest": "7" * 64},
            "policy_digest_mismatch": {"policy_digest": "7" * 64},
            "unresolved_unknown": {"unresolved_unknowns": ("cancellation race",)},
            "expired_attestation": {
                "intent_attestation": replace(
                    _attestation(), expires_at="2026-07-23T11:59:59Z"
                )
            },
        }

        for name, overrides in cases.items():
            with self.subTest(name=name):
                transport = FakeTransport(candidate_response())

                result = propose(safe_context(**overrides), transport=transport, now=NOW)

                self.assertEqual(result.decision, "abstain")
                self.assertTrue(result.reason_code)
                self.assertEqual(transport.calls, [])

    def test_runtime_contract_type_pollution_abstains_without_transport_call(self) -> None:
        cases = {
            "evidence_manifest": {"evidence_manifest": object()},
            "malformed_evidence_manifest": {
                "evidence_manifest": replace(_manifest(), base=object())
            },
            "intent_attestation": {"intent_attestation": object()},
        }

        for name, overrides in cases.items():
            with self.subTest(name=name):
                transport = FakeTransport(candidate_response())

                result = propose(safe_context(**overrides), transport=transport, now=NOW)

                self.assertEqual(result.decision, "abstain")
                self.assertTrue(result.reason_code)
                self.assertEqual(transport.calls, [])

    def test_transport_failures_return_abstain_after_one_fake_call(self) -> None:
        for name, error in {
            "http_failure": RuntimeError("HTTP 503"),
            "timeout": TimeoutError("model deadline exceeded"),
        }.items():
            with self.subTest(name=name):
                transport = FakeTransport(error)

                result = propose(safe_context(), transport=transport, now=NOW)

                self.assertEqual(result.decision, "abstain")
                self.assertTrue(result.reason_code)
                self.assertEqual(len(transport.calls), 1)

    def test_invalid_or_duplicate_json_returns_abstain(self) -> None:
        responses = {
            "truncated": '{"decision":"candidate"',
            "duplicate_key": (
                '{"decision":"abstain","decision":"candidate",'
                '"patch_format":"unified-diff","patch":"ignored"}'
            ),
            "trailing_content": candidate_response() + " not-json",
        }

        for name, response in responses.items():
            with self.subTest(name=name):
                transport = FakeTransport(response)

                result = propose(safe_context(), transport=transport, now=NOW)

                self.assertEqual(result.decision, "abstain")
                self.assertTrue(result.reason_code)
                self.assertEqual(len(transport.calls), 1)

    def test_response_over_budget_returns_abstain(self) -> None:
        transport = FakeTransport(candidate_response())
        context = safe_context(max_model_response_bytes=32)

        result = propose(context, transport=transport, now=NOW)

        self.assertEqual(result.decision, "abstain")
        self.assertTrue(result.reason_code)
        self.assertEqual(len(transport.calls), 1)


if __name__ == "__main__":
    unittest.main()
