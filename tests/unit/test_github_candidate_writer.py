"""RED contracts for the pure, fail-closed candidate bot-fork write planner.

The public seam only creates an in-memory plan.  It must not call GitHub,
execute Git, read files, or receive credentials; a separately trusted adapter
will perform any eventual bot-fork branch and draft-PR write.
"""

from __future__ import annotations

from dataclasses import replace
import inspect
import unittest

from ai_merge_platform.contracts import CandidateRecord, Revision, canonical_json_bytes, sha256_hex
from ai_merge_platform.github.candidate_writer import (
    CandidateWritePlan,
    CandidateWriteRequest,
    plan_candidate_write,
)
from ai_merge_platform.github.shadow import PullRequestEvent, ShadowHandoffDecision
from ai_merge_platform.verify.report import (
    ArtifactSummary,
    CheckReceipt,
    VerificationReport,
)


BASE = Revision(commit="a" * 40, tree="b" * 40)
LEFT = Revision(commit="c" * 40, tree="d" * 40)
RIGHT = Revision(commit="e" * 40, tree="f" * 40)
CLAIMED_TREE = "8" * 40
REPOSITORY = "KeepJoyTod/web"
BOT_FORK = "keepjoytod-ai-merge-bot/web"
BASE_BRANCH = "main"
PATCH = (
    "diff --git a/docs/example.txt b/docs/example.txt\n"
    "--- a/docs/example.txt\n"
    "+++ b/docs/example.txt\n"
    "@@ -1 +1 @@\n"
    "-old\n"
    "+new\n"
)


def candidate(**overrides: object) -> CandidateRecord:
    values: dict[str, object] = {
        "schema_version": "v1",
        "decision": "candidate",
        "base": {"commit": BASE.commit, "tree": BASE.tree},
        "left": {"commit": LEFT.commit, "tree": LEFT.tree},
        "right": {"commit": RIGHT.commit, "tree": RIGHT.tree},
        "evidence_manifest_digest": "1" * 64,
        "intent_digest": "2" * 64,
        "policy_digest": "3" * 64,
        "preimage_tree": LEFT.tree,
        "claimed_result_tree": CLAIMED_TREE,
        "patch_format": "unified-diff",
        "patch": PATCH,
        "patch_sha256": sha256_hex(PATCH.encode("utf-8")),
    }
    values.update(overrides)
    return CandidateRecord.from_dict(values)


def candidate_digest(record: CandidateRecord) -> str:
    return sha256_hex(
        canonical_json_bytes(
            {
                "schema_version": record.schema_version,
                "decision": record.decision,
                "base": {"commit": record.base.commit, "tree": record.base.tree},
                "left": {"commit": record.left.commit, "tree": record.left.tree},
                "right": {"commit": record.right.commit, "tree": record.right.tree},
                "evidence_manifest_digest": record.evidence_manifest_digest,
                "intent_digest": record.intent_digest,
                "policy_digest": record.policy_digest,
                "preimage_tree": record.preimage_tree,
                "claimed_result_tree": record.claimed_result_tree,
                "patch_format": record.patch_format,
                "patch_sha256": record.patch_sha256,
            }
        )
    )


def verification_report(record: CandidateRecord | None = None, **overrides: object) -> VerificationReport:
    record = record or candidate()
    values: dict[str, object] = {
        "schema_version": "v1",
        "repository_identity": REPOSITORY,
        "candidate_digest": candidate_digest(record),
        "base": record.base,
        "left": record.left,
        "right": record.right,
        "evidence_manifest_digest": record.evidence_manifest_digest,
        "evidence_artifact_digest": record.evidence_manifest_digest,
        "intent_digest": record.intent_digest,
        "policy_digest": record.policy_digest,
        "patch_sha256": record.patch_sha256,
        "claimed_result_tree": record.claimed_result_tree,
        "observed_result_tree": record.claimed_result_tree,
        "runner_profile_digest": "4" * 64,
        "trusted_producer": "isolated-default-deny-runner",
        "tool_versions": (("git", "2.45.0"),),
        "check_receipts": (CheckReceipt("unit", "success", None, 1, "5" * 64, 1),),
        "artifacts": (
            ArtifactSummary("junit", "6" * 64, 1, "none", 1, 0, 0, 0),
            ArtifactSummary("sarif", "7" * 64, 1, "none", 0, 0, 0, 0),
        ),
        "status": "success",
        "reason_code": None,
    }
    values.update(overrides)
    return VerificationReport(**values)


def handoff(record: CandidateRecord | None = None, report: VerificationReport | None = None, **overrides: object) -> ShadowHandoffDecision:
    record = record or candidate()
    report = report or verification_report(record)
    values: dict[str, object] = {
        "status": "ready",
        "reason_code": None,
        "event": PullRequestEvent(
            repository_identity=REPOSITORY,
            number=42,
            base_ref=BASE_BRANCH,
            base_sha=RIGHT.commit,
            head_sha=LEFT.commit,
            head_repository_identity=REPOSITORY,
            is_fork=False,
        ),
        "candidate_digest": candidate_digest(record),
        "verification_report_digest": report.digest,
    }
    values.update(overrides)
    return ShadowHandoffDecision(**values)


def request(**overrides: object) -> CandidateWriteRequest:
    record = candidate()
    report = verification_report(record)
    values: dict[str, object] = {
        "shadow_handoff": handoff(record, report),
        "candidate": record,
        "verification_report": report,
        "trigger_event": "workflow_dispatch",
        "trigger_actor": "keepjoytod-maintainer",
        "trigger_is_maintainer": True,
        "dispatch_id": "dispatch-20260725-0001",
        "dispatch_timestamp": "2026-07-25T00:00:00Z",
        "expected_upstream_repository_identity": REPOSITORY,
        "expected_bot_fork_repository_identity": BOT_FORK,
        "expected_base_branch": BASE_BRANCH,
        "candidate_branch_prefix": "ai-merge/candidates",
    }
    values.update(overrides)
    return CandidateWriteRequest(**values)


class CandidateBotForkWritePlannerTests(unittest.TestCase):
    def test_bound_maintainer_dispatch_returns_deterministic_draft_plan(self) -> None:
        first = plan_candidate_write(request())
        second = plan_candidate_write(request())

        self.assertIsInstance(first, CandidateWritePlan)
        self.assertEqual("ready", first.status)
        self.assertIsNone(first.reason_code)
        self.assertEqual(first, second)
        self.assertEqual(candidate_digest(candidate()), first.candidate_digest)
        self.assertEqual(verification_report(candidate()).digest, first.verification_report_digest)
        self.assertEqual("dispatch-20260725-0001", first.dispatch_id)
        self.assertEqual("2026-07-25T00:00:00Z", first.dispatch_timestamp)
        self.assertEqual("keepjoytod-maintainer", first.trigger_actor)
        self.assertEqual(
            f"ai-merge/candidates/{candidate_digest(candidate())[:12]}",
            first.draft_branch,
        )
        self.assertEqual(
            f"AI Merge candidate {candidate_digest(candidate())[:12]}",
            first.draft_pr_title,
        )

    def test_non_dispatch_or_untrusted_trigger_abstains(self) -> None:
        cases = {
            "pull_request": request(trigger_event="pull_request"),
            "not_maintainer": request(trigger_is_maintainer=False),
            "blank_actor": request(trigger_actor=""),
            "blank_dispatch": request(dispatch_id=""),
            "invalid_dispatch_timestamp": request(dispatch_timestamp="2026-07-25 00:00:00"),
        }

        for name, write_request in cases.items():
            with self.subTest(name=name):
                self.assertEqual("abstain", plan_candidate_write(write_request).status)

    def test_handoff_or_verification_not_ready_abstains(self) -> None:
        record = candidate()
        report = verification_report(record)
        cases = {
            "handoff_abstain": request(
                shadow_handoff=handoff(record, report, status="abstain", reason_code="STALE")
            ),
            "report_failure": request(
                verification_report=replace(report, status="failure", reason_code="CHECK_FAILED")
            ),
            "report_candidate_digest_mismatch": request(
                verification_report=replace(report, candidate_digest="9" * 64)
            ),
        }

        for name, write_request in cases.items():
            with self.subTest(name=name):
                self.assertEqual("abstain", plan_candidate_write(write_request).status)

    def test_stale_revision_or_target_identity_branch_path_abstains(self) -> None:
        stale_left = Revision(commit="9" * 40, tree=LEFT.tree)
        stale_record = candidate(left={"commit": stale_left.commit, "tree": stale_left.tree}, preimage_tree=stale_left.tree)
        stale_report = verification_report(stale_record)
        cases = {
            "stale_left": request(candidate=stale_record, verification_report=stale_report),
            "upstream_mismatch": request(expected_upstream_repository_identity="other/web"),
            "bot_fork_mismatch": request(expected_bot_fork_repository_identity=REPOSITORY),
            "base_branch_mismatch": request(expected_base_branch="release"),
            "unsafe_branch_prefix": request(candidate_branch_prefix="../refs/heads"),
        }

        for name, write_request in cases.items():
            with self.subTest(name=name):
                self.assertEqual("abstain", plan_candidate_write(write_request).status)

    def test_public_contract_carries_no_token_secret_or_raw_payload(self) -> None:
        prohibited = {"token", "access_token", "secret", "payload", "raw_payload", "raw_event"}
        for public_contract in (CandidateWriteRequest, CandidateWritePlan):
            self.assertFalse(prohibited & set(inspect.signature(public_contract).parameters))
        self.assertFalse(prohibited & set(inspect.signature(plan_candidate_write).parameters))


if __name__ == "__main__":
    unittest.main()
