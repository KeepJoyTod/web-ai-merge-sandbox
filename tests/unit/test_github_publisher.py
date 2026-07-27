from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import inspect
import unittest
from unittest.mock import patch

from ai_merge_platform.github.publisher import (
    PublicationAuthorization,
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
        "expected_candidate_branch_prefix": "ai-merge/candidates",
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


def receipt(plan: object, **overrides: object) -> PublicationReceipt:
    published_commit = "6" * 40
    values: dict[str, object] = {
        "upstream_repository_identity": plan.upstream_repository_identity,
        "bot_fork_repository_identity": plan.bot_fork_repository_identity,
        "target_base_branch": plan.target_base_branch,
        "draft_branch": plan.draft_branch,
        "parent_commit": plan.parent_commit,
        "published_commit": published_commit,
        "branch_head_sha": published_commit,
        "pr_head_sha": published_commit,
        "pr_base_sha": plan.source_base_sha,
        "observed_result_tree": plan.expected_result_tree,
        "draft_pr_number": 7,
        "draft_pr_title": plan.draft_pr_title,
        "is_draft": True,
    }
    values.update(overrides)
    return PublicationReceipt(**values)


class DelegatingReplayStore:
    """A non-SQLite adapter used to exercise the public replay-store seam."""

    def __init__(self, delegate: SqliteReplayStore) -> None:
        self._delegate = delegate

    def reserve(self, *args: object, **kwargs: object) -> object:
        return self._delegate.reserve(*args, **kwargs)

    def complete(self, *args: object, **kwargs: object) -> object:
        return self._delegate.complete(*args, **kwargs)

    def fail(self, *args: object, **kwargs: object) -> object:
        return self._delegate.fail(*args, **kwargs)

    def read(self, *args: object, **kwargs: object) -> object:
        return self._delegate.read(*args, **kwargs)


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

    def test_forged_plan_fields_fail_closed(self) -> None:
        assert self.plan.base is not None
        cases = (
            replace(self.plan, upstream_repository_identity="not an identity"),
            replace(self.plan, target_base_branch="../main"),
            replace(self.plan, source_head_sha="not-an-oid"),
            replace(self.plan, candidate_digest="not-a-digest"),
            replace(self.plan, patch_sha256="not-a-digest"),
            replace(self.plan, base=replace(self.plan.base, commit="not-an-oid")),
            replace(self.plan, parent_commit="7" * 40),
            replace(self.plan, draft_branch="other/prefix"),
            replace(self.plan, draft_pr_title="forged title"),
        )

        for index, forged_plan in enumerate(cases):
            with self.subTest(index=index):
                isolated = SqliteReplayStore(Path(self.temp.name) / f"forged-{index}.sqlite3")
                decision = authorize_candidate_publication(
                    self.authorization_request(
                        plan=forged_plan,
                        remote_state=remote_state(forged_plan),
                    ),
                    isolated,
                )
                self.assertEqual("abstain", decision.status)

    def test_plan_and_request_digests_cover_security_relevant_fields(self) -> None:
        baseline = authorize_candidate_publication(
            self.authorization_request(),
            SqliteReplayStore(Path(self.temp.name) / "digest-baseline.sqlite3"),
        )
        changed_plan = replace(self.plan, patch_sha256="4" * 64)
        changed = authorize_candidate_publication(
            self.authorization_request(
                plan=changed_plan,
                remote_state=remote_state(changed_plan),
            ),
            SqliteReplayStore(Path(self.temp.name) / "digest-changed.sqlite3"),
        )

        self.assertEqual("ready", baseline.status)
        self.assertEqual("ready", changed.status)
        self.assertIsNotNone(baseline.plan_digest)
        self.assertNotEqual(baseline.plan_digest, changed.plan_digest)
        self.assertNotEqual(baseline.request_digest, changed.request_digest)

    def test_non_sqlite_replay_store_adapter_is_accepted(self) -> None:
        delegate = SqliteReplayStore(Path(self.temp.name) / "delegating.sqlite3")
        decision = authorize_candidate_publication(
            self.authorization_request(),
            DelegatingReplayStore(delegate),
        )

        self.assertEqual("ready", decision.status)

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
            self.authorization_request(
                policy=policy(expected_candidate_branch_prefix="other/candidates")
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

        result = finalize_candidate_publication(
            authorization,
            receipt(self.plan),
            self.store,
            completed_at="2026-07-25T00:06:00Z",
        )

        self.assertEqual("success", result.status)
        self.assertIsNotNone(result.receipt_digest)

    def test_non_draft_or_mismatched_receipt_is_terminal_failure(self) -> None:
        authorization = authorize_candidate_publication(self.authorization_request(), self.store)

        result = finalize_candidate_publication(
            authorization,
            receipt(self.plan, is_draft=False),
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

    def test_published_commit_branch_and_pr_sha_receipt_must_match(self) -> None:
        cases = (
            {"branch_head_sha": "7" * 40},
            {"pr_head_sha": "7" * 40},
            {"pr_base_sha": "7" * 40},
            {"published_commit": "not-an-oid"},
        )
        for index, overrides in enumerate(cases):
            with self.subTest(overrides=overrides):
                store = SqliteReplayStore(Path(self.temp.name) / f"receipt-{index}.sqlite3")
                authorization = authorize_candidate_publication(
                    self.authorization_request(),
                    store,
                )
                result = finalize_candidate_publication(
                    authorization,
                    receipt(self.plan, **overrides),
                    store,
                    completed_at="2026-07-25T00:06:00Z",
                )
                self.assertEqual("failure", result.status)

    def test_expired_or_tampered_authorization_cannot_finalize(self) -> None:
        cases = (
            ("2026-07-25T01:00:00Z", None, "AUTHORIZATION_EXPIRED"),
            ("2026-07-25T00:06:00Z", "0" * 64, "AUTHORIZATION_INVALID"),
        )
        for index, (completed_at, digest, reason) in enumerate(cases):
            with self.subTest(reason=reason):
                store = SqliteReplayStore(Path(self.temp.name) / f"authorization-{index}.sqlite3")
                authorization = authorize_candidate_publication(
                    self.authorization_request(),
                    store,
                )
                if digest is not None:
                    authorization = replace(authorization, authorization_digest=digest)
                result = finalize_candidate_publication(
                    authorization,
                    receipt(self.plan),
                    store,
                    completed_at=completed_at,
                )
                self.assertEqual("failure", result.status)
                self.assertEqual(reason, result.reason_code)
                replay = store.read(self.plan.dispatch_id)
                assert replay is not None
                expected_state = "failed" if reason == "AUTHORIZATION_EXPIRED" else "pending"
                self.assertEqual(expected_state, replay.state)

    def test_public_authorization_carries_a_plan_digest(self) -> None:
        self.assertIn(
            "plan_digest",
            inspect.signature(PublicationAuthorization).parameters,
        )

    def test_tampered_authorization_plan_is_not_misclassified_as_receipt_failure(self) -> None:
        authorization = authorize_candidate_publication(
            self.authorization_request(),
            self.store,
        )
        authorization = replace(
            authorization,
            plan=replace(self.plan, parent_commit="7" * 40),
        )

        result = finalize_candidate_publication(
            authorization,
            receipt(self.plan),
            self.store,
            completed_at="2026-07-25T00:06:00Z",
        )

        self.assertEqual("failure", result.status)
        self.assertEqual("AUTHORIZATION_INVALID", result.reason_code)
        replay = self.store.read(self.plan.dispatch_id)
        assert replay is not None
        self.assertEqual("pending", replay.state)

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
