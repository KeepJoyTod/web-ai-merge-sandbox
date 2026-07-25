from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import inspect
import unittest
from unittest.mock import patch

from ai_merge_platform.github.publisher import (
    PublicationAuthorizationRequest,
    PublicationReceipt,
    PublisherPolicy,
    RemotePublicationState,
    TrustedIdentityProjection,
    authorize_candidate_publication,
    finalize_candidate_publication,
)
from ai_merge_platform.github.replay import SqliteReplayStore
from tests.unit.test_github_candidate_writer import BOT_FORK, REPOSITORY, request
from ai_merge_platform.github.candidate_writer import plan_candidate_write


WORKFLOW_REF = (
    "KeepJoyTod/web-ai-merge-sandbox/.github/workflows/"
    "ai-merge-publish.yml@refs/heads/main"
)
WORKFLOW_SHA = "9" * 40


def identity(**overrides: object) -> TrustedIdentityProjection:
    values: dict[str, object] = {
        "issuer": "https://token.actions.githubusercontent.com",
        "audience": "ai-merge-publisher",
        "subject": "repo:KeepJoyTod/web-ai-merge-sandbox:ref:refs/heads/main",
        "repository_identity": "KeepJoyTod/web-ai-merge-sandbox",
        "workflow_ref": WORKFLOW_REF,
        "workflow_sha": WORKFLOW_SHA,
        "actor": "keepjoytod-maintainer",
        "actor_id": 182201950,
        "run_id": "123456789",
        "run_attempt": 1,
        "issued_at": "2026-07-25T00:00:00Z",
        "expires_at": "2026-07-25T00:10:00Z",
    }
    values.update(overrides)
    return TrustedIdentityProjection(**values)


def policy(**overrides: object) -> PublisherPolicy:
    values: dict[str, object] = {
        "expected_issuer": "https://token.actions.githubusercontent.com",
        "expected_audience": "ai-merge-publisher",
        "expected_subject": "repo:KeepJoyTod/web-ai-merge-sandbox:ref:refs/heads/main",
        "expected_repository_identity": "KeepJoyTod/web-ai-merge-sandbox",
        "expected_workflow_ref": WORKFLOW_REF,
        "expected_workflow_sha": WORKFLOW_SHA,
        "allowed_actor_ids": frozenset({182201950}),
        "expected_upstream_repository_identity": REPOSITORY,
        "expected_bot_fork_repository_identity": BOT_FORK,
        "expected_base_branch": "main",
        "max_dispatch_age_seconds": 900,
        "clock_skew_seconds": 30,
    }
    values.update(overrides)
    return PublisherPolicy(**values)


def remote_state(plan: object, **overrides: object) -> RemotePublicationState:
    values: dict[str, object] = {
        "upstream_repository_identity": plan.upstream_repository_identity,
        "base_branch": plan.target_base_branch,
        "base_sha": plan.source_base_sha,
        "source_pull_number": plan.source_pull_number,
        "source_head_sha": plan.source_head_sha,
        "bot_fork_repository_identity": plan.bot_fork_repository_identity,
        "draft_branch": plan.draft_branch,
        "draft_branch_exists": False,
        "draft_pr_exists": False,
    }
    values.update(overrides)
    return RemotePublicationState(**values)


class PublisherAuthorizationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = SqliteReplayStore(Path(self.temp.name) / "publisher.sqlite3")
        self.plan = plan_candidate_write(request())

    def authorization_request(self, **overrides: object) -> PublicationAuthorizationRequest:
        values: dict[str, object] = {
            "plan": self.plan,
            "identity": identity(),
            "policy": policy(),
            "remote_state": remote_state(self.plan),
            "now": "2026-07-25T00:05:00Z",
        }
        values.update(overrides)
        return PublicationAuthorizationRequest(**values)

    def test_exact_trusted_projection_and_remote_state_reserve_once(self) -> None:
        first = authorize_candidate_publication(self.authorization_request(), self.store)
        second = authorize_candidate_publication(self.authorization_request(), self.store)

        self.assertEqual("ready", first.status)
        self.assertIsNotNone(first.authorization_digest)
        self.assertEqual("abstain", second.status)
        self.assertEqual("DISPATCH_REPLAY", second.reason_code)

    def test_identity_policy_time_and_destination_mismatch_fail_closed(self) -> None:
        cases = (
            self.authorization_request(identity=identity(audience="other")),
            self.authorization_request(identity=identity(actor_id=1)),
            self.authorization_request(identity=identity(workflow_sha="8" * 40)),
            self.authorization_request(now="2026-07-25T00:20:00Z"),
            self.authorization_request(
                remote_state=remote_state(self.plan, base_sha="7" * 40)
            ),
            self.authorization_request(
                remote_state=remote_state(self.plan, draft_branch_exists=True)
            ),
        )
        for candidate_request in cases:
            with self.subTest(candidate_request=candidate_request):
                isolated = SqliteReplayStore(Path(self.temp.name) / f"{id(candidate_request)}.sqlite3")
                self.assertEqual(
                    "abstain",
                    authorize_candidate_publication(candidate_request, isolated).status,
                )

    def test_final_receipt_must_be_draft_and_exactly_bound(self) -> None:
        authorization = authorize_candidate_publication(self.authorization_request(), self.store)
        receipt = PublicationReceipt(
            upstream_repository_identity=self.plan.upstream_repository_identity,
            bot_fork_repository_identity=self.plan.bot_fork_repository_identity,
            target_base_branch=self.plan.target_base_branch,
            draft_branch=self.plan.draft_branch,
            parent_commit=self.plan.parent_commit,
            observed_result_tree=self.plan.expected_result_tree,
            draft_pr_number=7,
            draft_pr_title=self.plan.draft_pr_title,
            is_draft=True,
        )

        result = finalize_candidate_publication(
            authorization,
            receipt,
            self.store,
            completed_at="2026-07-25T00:06:00Z",
        )

        self.assertEqual("success", result.status)
        self.assertIsNotNone(result.receipt_digest)

    def test_non_draft_or_mismatched_receipt_is_terminal_failure(self) -> None:
        authorization = authorize_candidate_publication(self.authorization_request(), self.store)
        receipt = PublicationReceipt(
            upstream_repository_identity=self.plan.upstream_repository_identity,
            bot_fork_repository_identity=self.plan.bot_fork_repository_identity,
            target_base_branch=self.plan.target_base_branch,
            draft_branch=self.plan.draft_branch,
            parent_commit=self.plan.parent_commit,
            observed_result_tree=self.plan.expected_result_tree,
            draft_pr_number=7,
            draft_pr_title=self.plan.draft_pr_title,
            is_draft=False,
        )

        result = finalize_candidate_publication(
            authorization,
            receipt,
            self.store,
            completed_at="2026-07-25T00:06:00Z",
        )

        self.assertEqual("failure", result.status)
        replay = self.store.reserve(
            self.plan.dispatch_id,
            authorization.request_digest,
            now_epoch=200,
            expires_epoch=300,
        )
        self.assertEqual("DISPATCH_REPLAY", replay.reason_code)

    def test_storage_failure_and_invalid_completion_time_fail_closed(self) -> None:
        with patch.object(
            self.store,
            "reserve",
            side_effect=sqlite3.OperationalError("database is locked"),
        ):
            decision = authorize_candidate_publication(
                self.authorization_request(),
                self.store,
            )
        self.assertEqual("abstain", decision.status)
        self.assertEqual("REPLAY_STORE_UNAVAILABLE", decision.reason_code)

        authorization = authorize_candidate_publication(
            self.authorization_request(),
            self.store,
        )
        result = finalize_candidate_publication(
            authorization,
            object(),
            self.store,
            completed_at="not-a-time",
        )
        self.assertEqual("failure", result.status)

    def test_public_contracts_contain_no_token_secret_patch_or_raw_payload(self) -> None:
        prohibited = {"token", "secret", "patch", "raw_payload", "raw_event"}
        for contract in (
            PublicationAuthorizationRequest,
            PublicationReceipt,
            PublisherPolicy,
            RemotePublicationState,
            TrustedIdentityProjection,
        ):
            self.assertFalse(prohibited & set(inspect.signature(contract).parameters))

    def test_governance_template_is_disabled_and_has_no_bypass(self) -> None:
        root = Path(__file__).resolve().parents[2]
        payload = json.loads(
            (root / "docs/contracts/ai-merge-github-governance.template.json").read_text(
                encoding="utf-8"
            )
        )

        self.assertEqual("disabled-until-owner-approval", payload["status"])
        self.assertEqual([], payload["bypass_actors"])
        self.assertFalse(payload["allow_force_push"])
        self.assertFalse(payload["allow_deletion"])
        self.assertFalse(payload["merge_queue"]["enabled"])
        self.assertTrue(payload["merge_queue"]["require_merge_group_revalidation"])
        self.assertIsNone(payload["required_workflow"]["workflow_id"])


if __name__ == "__main__":
    unittest.main()
