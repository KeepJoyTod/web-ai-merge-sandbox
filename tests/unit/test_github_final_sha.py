from __future__ import annotations

from dataclasses import replace
import inspect
from pathlib import Path
import unittest

from ai_merge_platform.github.final_sha import (
    FinalShaGateRequest,
    FinalShaVerification,
    evaluate_final_sha_gate,
)


REPOSITORY = "KeepJoyTod/web-ai-merge-sandbox"
BASE_SHA = "a" * 40
PR_HEAD_SHA = "b" * 40
QUEUE_SHA = "c" * 40
REPORT_DIGEST = "d" * 64
CHECK_NAME = "AI Merge Final SHA / Final SHA static revalidation"
PRODUCER = "github-actions:trusted-default-branch"


def receipt(subject_sha: str) -> FinalShaVerification:
    return FinalShaVerification(
        subject_sha=subject_sha,
        base_sha=BASE_SHA,
        check_name=CHECK_NAME,
        trusted_producer=PRODUCER,
        report_digest=REPORT_DIGEST,
        conclusion="success",
    )


def pull_request_event() -> dict[str, object]:
    return {
        "event_name": "pull_request_target",
        "action": "synchronize",
        "repository": {"full_name": REPOSITORY},
        "pull_request": {
            "number": 2,
            "base": {"ref": "main", "sha": BASE_SHA},
            "head": {"sha": PR_HEAD_SHA},
        },
    }


def merge_group_event() -> dict[str, object]:
    return {
        "event_name": "merge_group",
        "action": "checks_requested",
        "repository": {"full_name": REPOSITORY},
        "merge_group": {
            "base_ref": "refs/heads/main",
            "base_sha": BASE_SHA,
            "head_ref": "refs/heads/gh-readonly-queue/main/pr-2-deadbeef",
            "head_sha": QUEUE_SHA,
        },
    }


def request(event: object, verification: object) -> FinalShaGateRequest:
    return FinalShaGateRequest(
        event_payload=event,
        verification=verification,
        expected_repository_identity=REPOSITORY,
        expected_base_ref="main",
        expected_check_name=CHECK_NAME,
        expected_trusted_producer=PRODUCER,
    )


class FinalShaGateTests(unittest.TestCase):
    def test_pull_request_head_is_bound_to_success_receipt(self) -> None:
        decision = evaluate_final_sha_gate(request(pull_request_event(), receipt(PR_HEAD_SHA)))

        self.assertEqual("ready", decision.status)
        self.assertEqual("pull_request", decision.stage)
        self.assertEqual(PR_HEAD_SHA, decision.final_sha)
        self.assertEqual(2, decision.source_pull_number)

    def test_merge_group_requires_new_final_sha_receipt(self) -> None:
        ready = evaluate_final_sha_gate(request(merge_group_event(), receipt(QUEUE_SHA)))
        stale = evaluate_final_sha_gate(request(merge_group_event(), receipt(PR_HEAD_SHA)))

        self.assertEqual("ready", ready.status)
        self.assertEqual("merge_group", ready.stage)
        self.assertEqual(QUEUE_SHA, ready.final_sha)
        self.assertEqual("abstain", stale.status)
        self.assertEqual("FINAL_SHA_MISMATCH", stale.reason_code)

    def test_unknown_or_non_success_receipt_fails_closed(self) -> None:
        cases = (
            replace(receipt(PR_HEAD_SHA), conclusion="neutral"),
            replace(receipt(PR_HEAD_SHA), check_name="other"),
            replace(receipt(PR_HEAD_SHA), trusted_producer="untrusted"),
            replace(receipt(PR_HEAD_SHA), report_digest="not-a-digest"),
        )
        for verification in cases:
            with self.subTest(verification=verification):
                self.assertEqual(
                    "abstain",
                    evaluate_final_sha_gate(request(pull_request_event(), verification)).status,
                )

    def test_repository_base_and_action_mismatch_fail_closed(self) -> None:
        wrong_repository = pull_request_event()
        wrong_repository["repository"] = {"full_name": "other/repository"}
        wrong_base = merge_group_event()
        wrong_base["merge_group"]["base_ref"] = "refs/heads/release"  # type: ignore[index]
        wrong_action = pull_request_event()
        wrong_action["action"] = "closed"

        for event in (wrong_repository, wrong_base, wrong_action, {}, None):
            with self.subTest(event=event):
                self.assertEqual(
                    "abstain",
                    evaluate_final_sha_gate(request(event, receipt(PR_HEAD_SHA))).status,
                )

    def test_public_contract_carries_no_token_or_raw_event(self) -> None:
        prohibited = {"token", "secret", "raw_event", "raw_payload"}
        for contract in (FinalShaGateRequest, FinalShaVerification):
            self.assertFalse(prohibited & set(inspect.signature(contract).parameters))

    def test_workflow_and_codeowners_are_static_fail_closed_bootstrap(self) -> None:
        root = Path(__file__).resolve().parents[2]
        workflow = (root / ".github/workflows/ai-merge-final-sha.yml").read_text(
            encoding="utf-8"
        )
        codeowners = (root / ".github/CODEOWNERS").read_text(encoding="utf-8")

        self.assertIn("merge_group:", workflow)
        self.assertIn("pull_request_target:", workflow)
        self.assertNotIn("\n  pull_request:\n", workflow)
        self.assertIn("contents: read", workflow)
        self.assertNotIn("contents: write", workflow)
        self.assertIn(
            "actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683",
            workflow,
        )
        self.assertIn("QUEUE_HEAD_SHA", workflow)
        self.assertIn("* @KeepJoyTod", codeowners)


if __name__ == "__main__":
    unittest.main()
