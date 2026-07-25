"""RED contracts for the local, side-effect-free GitHub shadow handoff gate.

The gate receives an untrusted pull-request webhook payload but only produces a
bounded local decision.  These tests deliberately invoke no network client,
subprocess, filesystem adapter, credential provider, or GitHub write API.
"""

from __future__ import annotations

from dataclasses import replace
import inspect
from types import MappingProxyType
import unittest

from ai_merge_platform.contracts import (
    CandidateRecord,
    EvidenceManifest,
    IntentAttestation,
    OwnerAttestation,
    Revision,
    canonical_json_bytes,
    sha256_hex,
)
from ai_merge_platform.eligibility import CandidateEligibilityDecision
from ai_merge_platform.github.shadow import (
    PullRequestEvent,
    ShadowHandoffDecision,
    evaluate_shadow_handoff,
)
from ai_merge_platform.model.contracts import ProposalContext
from ai_merge_platform.verify.contracts import (
    CandidateVerificationReport,
    CheckResult,
    VerificationCheck,
    VerificationContext,
)
from ai_merge_platform.verify.report import (
    ArtifactSummary,
    CheckReceipt,
    VerificationReport,
    build_verification_report,
)


BASE = Revision(commit="a" * 40, tree="b" * 40)
LEFT = Revision(commit="c" * 40, tree="d" * 40)
RIGHT = Revision(commit="e" * 40, tree="f" * 40)
CLAIMED_TREE = "8" * 40
INTENT_DIGEST = "4" * 64
POLICY_DIGEST = "3" * 64
RUNNER_PROFILE_DIGEST = "2" * 64
OUTPUT_DIGEST = "1" * 64
JUNIT_DIGEST = "9" * 64
SARIF_DIGEST = "0" * 64
REPOSITORY = "KeepJoyTod/web"
BASE_REF = "main"
TRUSTED_VERIFIER = "isolated-default-deny-runner"
PATCH = (
    "diff --git a/docs/example.txt b/docs/example.txt\n"
    "--- a/docs/example.txt\n"
    "+++ b/docs/example.txt\n"
    "@@ -1 +1 @@\n"
    "-old\n"
    "+new\n"
)
EVIDENCE_MANIFEST_DIGEST = sha256_hex(
    canonical_json_bytes(
        {
            "schema_version": "v1",
            "repository_identity": REPOSITORY,
            "git_object_format": "sha1",
            "git_version": "2.45.0",
            "base": {"commit": BASE.commit, "tree": BASE.tree},
            "left": {"commit": LEFT.commit, "tree": LEFT.tree},
            "right": {"commit": RIGHT.commit, "tree": RIGHT.tree},
            "policy_digest": POLICY_DIGEST,
            "intent_digest": INTENT_DIGEST,
        }
    )
)
ARTIFACT_MANIFEST = {"artifact_kind": "evidence-v2"}
ARTIFACT_DIGEST = sha256_hex(canonical_json_bytes(ARTIFACT_MANIFEST))
_DEFAULT_EVENT = object()


def candidate(**overrides: object) -> CandidateRecord:
    values: dict[str, object] = {
        "schema_version": "v1",
        "decision": "candidate",
        "base": {"commit": BASE.commit, "tree": BASE.tree},
        "left": {"commit": LEFT.commit, "tree": LEFT.tree},
        "right": {"commit": RIGHT.commit, "tree": RIGHT.tree},
        "evidence_manifest_digest": EVIDENCE_MANIFEST_DIGEST,
        "intent_digest": INTENT_DIGEST,
        "policy_digest": POLICY_DIGEST,
        "preimage_tree": LEFT.tree,
        "claimed_result_tree": CLAIMED_TREE,
        "patch_format": "unified-diff",
        "patch": PATCH,
        "patch_sha256": sha256_hex(PATCH.encode("utf-8")),
    }
    values.update(overrides)
    return CandidateRecord.from_dict(values)


def proposal_context(**overrides: object) -> ProposalContext:
    evidence = EvidenceManifest(
        schema_version="v1",
        repository_identity=REPOSITORY,
        git_object_format="sha1",
        git_version="2.45.0",
        base=BASE,
        left=LEFT,
        right=RIGHT,
        policy_digest=POLICY_DIGEST,
        intent_digest=INTENT_DIGEST,
    )
    attestation = IntentAttestation(
        schema_version="v2",
        repository_identity=REPOSITORY,
        artifact_digest=ARTIFACT_DIGEST,
        producer_id="trusted-evidence-collector",
        run_id="run-20260725-0001",
        base=BASE,
        left=LEFT,
        right=RIGHT,
        intent_digest=INTENT_DIGEST,
        policy_digest=POLICY_DIGEST,
        trusted_approval_source="github-codeowners",
        owner_attestations=MappingProxyType(
            {
                "left": OwnerAttestation("team-left", "2026-07-25T00:00:00Z"),
                "right": OwnerAttestation("team-right", "2026-07-25T00:00:00Z"),
            }
        ),
        issued_at="2026-07-25T00:00:00Z",
        expires_at="2026-07-26T00:00:00Z",
    )
    values: dict[str, object] = {
        "base": BASE,
        "left": LEFT,
        "right": RIGHT,
        "evidence_manifest": evidence,
        "intent_attestation": attestation,
        "evidence_artifact_manifest": {**ARTIFACT_MANIFEST, "artifact_digest": ARTIFACT_DIGEST},
        "evidence_manifest_digest": EVIDENCE_MANIFEST_DIGEST,
        "trusted_evidence_manifest_digest": EVIDENCE_MANIFEST_DIGEST,
        "evidence_artifact_digest": ARTIFACT_DIGEST,
        "trusted_evidence_artifact_digest": ARTIFACT_DIGEST,
        "evidence_producer_id": "trusted-evidence-collector",
        "trusted_evidence_producer_id": "trusted-evidence-collector",
        "evidence_run_id": "run-20260725-0001",
        "trusted_evidence_run_id": "run-20260725-0001",
        "trusted_approval_source": "github-codeowners",
        "trusted_left_owner_id": "team-left",
        "trusted_right_owner_id": "team-right",
        "trusted_left_owner_attested_at": "2026-07-25T00:00:00Z",
        "trusted_right_owner_attested_at": "2026-07-25T00:00:00Z",
        "intent_digest": INTENT_DIGEST,
        "policy_digest": POLICY_DIGEST,
        "eligibility": CandidateEligibilityDecision(eligible=True, reason_codes=()),
        "path_closure": ("docs/example.txt",),
        "prompt_digest": "7" * 64,
        "provider_config_fingerprint": "6" * 64,
        "unresolved_unknowns": (),
        "max_model_response_bytes": 16_384,
    }
    values.update(overrides)
    return ProposalContext(**values)


def verification_report(record: CandidateRecord | None = None, **overrides: object) -> VerificationReport:
    record = record or candidate()
    context = VerificationContext(
        candidate=record,
        left_tree=record.left.tree,
        required_checks=(VerificationCheck("unit", ("make", "unit-test"), ".", 60, 1024),),
        trusted_producer=TRUSTED_VERIFIER,
    )
    verification = CandidateVerificationReport(
        status="success",
        reason_code=None,
        claimed_result_tree=record.claimed_result_tree,
        observed_result_tree=record.claimed_result_tree,
        check_results=(CheckResult("success", None),),
        trusted_producer=TRUSTED_VERIFIER,
    )
    report = build_verification_report(
        context,
        verification,
        repository_identity=REPOSITORY,
        evidence_artifact_digest=record.evidence_manifest_digest,
        runner_profile_digest=RUNNER_PROFILE_DIGEST,
        tool_versions={"git": "2.45.0"},
        check_receipts=(CheckReceipt("unit", "success", None, 1, OUTPUT_DIGEST, 1),),
        artifacts=(
            ArtifactSummary("junit", JUNIT_DIGEST, 1, "none", 1, 0, 0, 0),
            ArtifactSummary("sarif", SARIF_DIGEST, 1, "none", 0, 0, 0, 0),
        ),
        required_artifact_kinds=("junit", "sarif"),
    )
    return replace(report, **overrides)


def event_payload(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "action": "synchronize",
        "repository": {"full_name": REPOSITORY},
        "pull_request": {
            "number": 42,
            "head": {
                "sha": LEFT.commit,
                "repo": {"full_name": "contributor/web-fork"},
            },
            "base": {
                "ref": BASE_REF,
                "sha": RIGHT.commit,
                "repo": {"full_name": REPOSITORY},
            },
        },
    }
    values.update(overrides)
    return values


def evaluate(
    payload: object = _DEFAULT_EVENT,
    *,
    context: ProposalContext | None = None,
    record: CandidateRecord | None = None,
    report: VerificationReport | None = None,
    expected_repository_identity: str = REPOSITORY,
    expected_base_ref: str = BASE_REF,
    trusted_verifier: str = TRUSTED_VERIFIER,
) -> ShadowHandoffDecision:
    record = record or candidate()
    return evaluate_shadow_handoff(
        event_payload() if payload is _DEFAULT_EVENT else payload,
        proposal_context=proposal_context() if context is None else context,
        candidate=record,
        verification_report=verification_report(candidate()) if report is None else report,
        expected_repository_identity=expected_repository_identity,
        expected_base_ref=expected_base_ref,
        trusted_verifier=trusted_verifier,
    )


class GitHubShadowHandoffTests(unittest.TestCase):
    def test_trusted_bound_synchronize_event_is_ready(self) -> None:
        decision = evaluate()

        self.assertIsInstance(decision, ShadowHandoffDecision)
        self.assertEqual("ready", decision.status)
        self.assertIsNone(decision.reason_code)

    def test_stale_head_or_base_sha_abstains(self) -> None:
        stale_head = event_payload()
        stale_head["pull_request"]["head"]["sha"] = "1" * 40  # type: ignore[index]
        stale_base = event_payload()
        stale_base["pull_request"]["base"]["sha"] = "2" * 40  # type: ignore[index]

        for name, payload in {"head": stale_head, "base": stale_base}.items():
            with self.subTest(name=name):
                self.assertEqual("abstain", evaluate(payload).status)

    def test_repository_and_base_branch_mismatches_abstain(self) -> None:
        wrong_repository = event_payload(repository={"full_name": "other/web"})
        wrong_base_repo = event_payload()
        wrong_base_repo["pull_request"]["base"]["repo"]["full_name"] = "other/web"  # type: ignore[index]
        wrong_branch = event_payload()
        wrong_branch["pull_request"]["base"]["ref"] = "release"  # type: ignore[index]

        for name, payload in {
            "repository": wrong_repository,
            "base_repository": wrong_base_repo,
            "base_ref": wrong_branch,
        }.items():
            with self.subTest(name=name):
                self.assertEqual("abstain", evaluate(payload).status)

    def test_context_and_candidate_binding_tampering_abstains(self) -> None:
        altered = Revision(commit="1" * 40, tree="2" * 40)
        cases = {
            "base": {"context": proposal_context(base=altered)},
            "left": {"context": proposal_context(left=altered)},
            "right": {"context": proposal_context(right=altered)},
            "evidence": {"context": proposal_context(evidence_manifest_digest="6" * 64)},
            "intent": {"context": proposal_context(intent_digest="6" * 64)},
            "policy": {"context": proposal_context(policy_digest="6" * 64)},
            "candidate_is_abstain": {
                "record": CandidateRecord.from_dict(
                    {
                        "schema_version": "v1",
                        "decision": "abstain",
                        "base": {"commit": BASE.commit, "tree": BASE.tree},
                        "left": {"commit": LEFT.commit, "tree": LEFT.tree},
                        "right": {"commit": RIGHT.commit, "tree": RIGHT.tree},
                        "evidence_manifest_digest": EVIDENCE_MANIFEST_DIGEST,
                        "intent_digest": INTENT_DIGEST,
                        "policy_digest": POLICY_DIGEST,
                        "reason_code": "model_abstained",
                    }
                )
            },
        }

        for name, kwargs in cases.items():
            with self.subTest(name=name):
                self.assertEqual("abstain", evaluate(**kwargs).status)

    def test_verification_failure_unknown_producer_and_binding_tampering_abstain(self) -> None:
        record = candidate()
        report = verification_report(record)
        altered = Revision(commit="1" * 40, tree="2" * 40)
        cases = {
            "failure": replace(report, status="failure", reason_code="CHECK_RECEIPT_NOT_SUCCESS"),
            "unknown_producer": replace(report, trusted_producer="other-runner"),
            "base": replace(report, base=altered),
            "left": replace(report, left=altered),
            "right": replace(report, right=altered),
            "candidate_digest": replace(report, candidate_digest="6" * 64),
            "evidence": replace(report, evidence_manifest_digest="6" * 64),
            "intent": replace(report, intent_digest="6" * 64),
            "policy": replace(report, policy_digest="6" * 64),
            "patch": replace(report, patch_sha256="6" * 64),
            "claimed_tree": replace(report, claimed_result_tree="6" * 40),
            "observed_tree": replace(report, observed_result_tree="6" * 40),
        }

        for name, altered_report in cases.items():
            with self.subTest(name=name):
                self.assertEqual("abstain", evaluate(record=record, report=altered_report).status)

    def test_malformed_event_never_raises_and_abstains(self) -> None:
        malformed_payloads: tuple[object, ...] = (
            None,
            "not-an-event",
            {},
            {"action": "closed"},
            {"action": "opened", "repository": {"full_name": REPOSITORY}},
            event_payload(pull_request={"number": "42"}),
            event_payload(action="edited"),
        )

        for payload in malformed_payloads:
            with self.subTest(payload=repr(payload)):
                decision = evaluate(payload)
                self.assertIsInstance(decision, ShadowHandoffDecision)
                self.assertEqual("abstain", decision.status)
                self.assertIsInstance(decision.reason_code, str)

    def test_fork_payload_is_not_rejected_and_public_contract_has_no_token_or_raw_payload(self) -> None:
        fork = event_payload()
        fork["pull_request"]["head"]["repo"]["full_name"] = "external/fork"  # type: ignore[index]
        fork["installation"] = {"id": 12345}
        fork["sender"] = {"login": "untrusted-user"}
        fork["pull_request"]["body"] = "untrusted text"  # type: ignore[index]

        decision = evaluate(fork)

        self.assertEqual("ready", decision.status)
        prohibited = {"token", "access_token", "secret", "payload", "raw_payload", "raw_event"}
        for public_contract in (PullRequestEvent, ShadowHandoffDecision):
            self.assertFalse(prohibited & set(inspect.signature(public_contract).parameters))


if __name__ == "__main__":
    unittest.main()
