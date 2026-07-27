from __future__ import annotations

import unittest

from ai_merge_platform.github.governance import (
    GovernanceActivationProjection,
    GovernancePreflightRequest,
    ObservedGovernanceInventory,
    ObservedRequiredGate,
    evaluate_governance_activation_preflight,
)


REPOSITORY = "KeepJoyTod/web-ai-merge-sandbox"
BRANCH = "main"
WORKFLOW_ID = 123456
CHECK_CONTEXT = "AI Merge Gate / production gate"
INTEGRATION_ID = 15368


def production_gate(**overrides: object) -> ObservedRequiredGate:
    values: dict[str, object] = {
        "workflow_id": WORKFLOW_ID,
        "check_context": CHECK_CONTEXT,
        "integration_id": INTEGRATION_ID,
        "gate_role": "production-gate",
        "covers_pull_request": True,
        "covers_merge_group": True,
    }
    values.update(overrides)
    return ObservedRequiredGate(**values)


def projection(**overrides: object) -> GovernanceActivationProjection:
    values: dict[str, object] = {
        "repository_identity": REPOSITORY,
        "branch": BRANCH,
        "owner_approved": True,
        "owner_approval_reference": "approval-20260725-001",
        "required_workflow_id": WORKFLOW_ID,
        "required_check_context": CHECK_CONTEXT,
        "required_check_integration_id": INTEGRATION_ID,
        "required_code_owner_reviews": 1,
        "dismiss_stale_reviews": True,
        "require_last_push_approval": True,
        "bypass_actor_ids": (),
        "allow_force_push": False,
        "allow_deletion": False,
        "merge_queue_enabled": True,
        "require_final_sha_revalidation": True,
    }
    values.update(overrides)
    return GovernanceActivationProjection(**values)


def inventory(**overrides: object) -> ObservedGovernanceInventory:
    values: dict[str, object] = {
        "repository_identity": REPOSITORY,
        "default_branch": BRANCH,
        "ruleset_feature_available": True,
        "merge_queue_feature_available": True,
        "required_gates": (production_gate(),),
        "code_owner_actor_ids": (101, 202),
    }
    values.update(overrides)
    return ObservedGovernanceInventory(**values)


class GovernanceActivationPreflightTests(unittest.TestCase):
    def test_default_unresolved_template_projection_abstains(self) -> None:
        unresolved = projection(
            owner_approved=False,
            owner_approval_reference=None,
            required_workflow_id=None,
            required_check_context=None,
            required_check_integration_id=None,
            merge_queue_enabled=False,
        )

        decision = evaluate_governance_activation_preflight(
            GovernancePreflightRequest(
                desired=unresolved,
                observed=inventory(required_gates=()),
                expected_repository_identity=REPOSITORY,
                expected_branch=BRANCH,
            )
        )

        self.assertEqual("abstain", decision.status)
        self.assertEqual("OWNER_APPROVAL_REQUIRED", decision.reason_code)
        self.assertEqual((), decision.change_batch)

    def test_exact_safe_inventory_is_ready_for_evaluate_only(self) -> None:
        decision = evaluate_governance_activation_preflight(
            GovernancePreflightRequest(
                desired=projection(),
                observed=inventory(),
                expected_repository_identity=REPOSITORY,
                expected_branch=BRANCH,
            )
        )

        self.assertEqual("ready-for-evaluate", decision.status)
        self.assertIsNone(decision.reason_code)
        self.assertEqual(REPOSITORY, decision.repository_identity)
        self.assertEqual(BRANCH, decision.branch)
        self.assertEqual(
            (
                "bind-required-production-gate",
                "upsert-main-ruleset-evaluate",
                "validate-merge-queue-final-sha",
            ),
            decision.change_batch,
        )

    def test_repository_and_branch_must_match_expected_and_observed(self) -> None:
        cases = (
            (
                projection(repository_identity="KeepJoyTod/other"),
                inventory(),
                "REPOSITORY_MISMATCH",
            ),
            (
                projection(),
                inventory(repository_identity="KeepJoyTod/other"),
                "REPOSITORY_MISMATCH",
            ),
            (projection(branch="release"), inventory(), "BRANCH_MISMATCH"),
            (
                projection(),
                inventory(default_branch="release"),
                "BRANCH_MISMATCH",
            ),
        )

        for desired, observed, reason_code in cases:
            with self.subTest(reason_code=reason_code, desired=desired, observed=observed):
                decision = evaluate_governance_activation_preflight(
                    GovernancePreflightRequest(
                        desired=desired,
                        observed=observed,
                        expected_repository_identity=REPOSITORY,
                        expected_branch=BRANCH,
                    )
                )
                self.assertEqual("abstain", decision.status)
                self.assertEqual(reason_code, decision.reason_code)
                self.assertEqual((), decision.change_batch)

    def test_owner_approval_requires_a_bounded_reference(self) -> None:
        for reference in (None, "", "x" * 257):
            with self.subTest(reference=reference):
                decision = evaluate_governance_activation_preflight(
                    GovernancePreflightRequest(
                        desired=projection(owner_approval_reference=reference),
                        observed=inventory(),
                        expected_repository_identity=REPOSITORY,
                        expected_branch=BRANCH,
                    )
                )
                self.assertEqual("abstain", decision.status)
                self.assertEqual("OWNER_APPROVAL_REQUIRED", decision.reason_code)

    def test_required_workflow_check_and_integration_must_be_resolved(self) -> None:
        cases = (
            (projection(required_workflow_id=None), "REQUIRED_WORKFLOW_UNRESOLVED"),
            (projection(required_workflow_id=0), "REQUIRED_WORKFLOW_UNRESOLVED"),
            (
                projection(required_check_context=None),
                "REQUIRED_CHECK_CONTEXT_UNRESOLVED",
            ),
            (
                projection(required_check_context=""),
                "REQUIRED_CHECK_CONTEXT_UNRESOLVED",
            ),
            (
                projection(required_check_integration_id=None),
                "REQUIRED_CHECK_INTEGRATION_UNRESOLVED",
            ),
            (
                projection(required_check_integration_id=0),
                "REQUIRED_CHECK_INTEGRATION_UNRESOLVED",
            ),
        )

        for desired, reason_code in cases:
            with self.subTest(reason_code=reason_code, desired=desired):
                decision = evaluate_governance_activation_preflight(
                    GovernancePreflightRequest(
                        desired=desired,
                        observed=inventory(),
                        expected_repository_identity=REPOSITORY,
                        expected_branch=BRANCH,
                    )
                )
                self.assertEqual("abstain", decision.status)
                self.assertEqual(reason_code, decision.reason_code)

    def test_exactly_one_production_gate_must_match_required_binding(self) -> None:
        cases = (
            (inventory(required_gates=()), "REQUIRED_GATE_NOT_UNIQUE"),
            (
                inventory(
                    required_gates=(
                        production_gate(),
                        production_gate(
                            workflow_id=WORKFLOW_ID + 1,
                            check_context="AI Merge Gate / duplicate",
                        ),
                    )
                ),
                "REQUIRED_GATE_NOT_UNIQUE",
            ),
            (
                inventory(
                    required_gates=(production_gate(workflow_id=WORKFLOW_ID + 1),)
                ),
                "REQUIRED_GATE_BINDING_MISMATCH",
            ),
            (
                inventory(
                    required_gates=(
                        production_gate(integration_id=INTEGRATION_ID + 1),
                    )
                ),
                "REQUIRED_GATE_BINDING_MISMATCH",
            ),
        )

        for observed, reason_code in cases:
            with self.subTest(reason_code=reason_code, observed=observed):
                decision = evaluate_governance_activation_preflight(
                    GovernancePreflightRequest(
                        desired=projection(),
                        observed=observed,
                        expected_repository_identity=REPOSITORY,
                        expected_branch=BRANCH,
                    )
                )
                self.assertEqual("abstain", decision.status)
                self.assertEqual(reason_code, decision.reason_code)

    def test_advisory_or_incomplete_gate_cannot_be_required(self) -> None:
        cases = (
            (
                production_gate(gate_role="shadow-advisory"),
                "ADVISORY_CHECK_REQUIRED",
            ),
            (
                production_gate(gate_role="final-sha-static-advisory"),
                "ADVISORY_CHECK_REQUIRED",
            ),
            (
                production_gate(covers_pull_request=False),
                "REQUIRED_GATE_EVENT_COVERAGE_INCOMPLETE",
            ),
            (
                production_gate(covers_merge_group=False),
                "REQUIRED_GATE_EVENT_COVERAGE_INCOMPLETE",
            ),
        )

        for gate, reason_code in cases:
            with self.subTest(reason_code=reason_code, gate=gate):
                decision = evaluate_governance_activation_preflight(
                    GovernancePreflightRequest(
                        desired=projection(),
                        observed=inventory(required_gates=(gate,)),
                        expected_repository_identity=REPOSITORY,
                        expected_branch=BRANCH,
                    )
                )
                self.assertEqual("abstain", decision.status)
                self.assertEqual(reason_code, decision.reason_code)

    def test_human_gate_and_no_bypass_controls_are_mandatory(self) -> None:
        cases = (
            (
                projection(required_code_owner_reviews=0),
                inventory(),
                "INDEPENDENT_CODE_OWNER_REQUIRED",
            ),
            (
                projection(),
                inventory(code_owner_actor_ids=(101,)),
                "INDEPENDENT_CODE_OWNER_REQUIRED",
            ),
            (
                projection(dismiss_stale_reviews=False),
                inventory(),
                "STALE_REVIEW_DISMISSAL_REQUIRED",
            ),
            (
                projection(require_last_push_approval=False),
                inventory(),
                "LAST_PUSH_APPROVAL_REQUIRED",
            ),
            (
                projection(bypass_actor_ids=(999,)),
                inventory(),
                "BYPASS_ACTORS_PRESENT",
            ),
            (projection(allow_force_push=True), inventory(), "FORCE_PUSH_ALLOWED"),
            (projection(allow_deletion=True), inventory(), "DELETION_ALLOWED"),
        )

        for desired, observed, reason_code in cases:
            with self.subTest(reason_code=reason_code):
                decision = evaluate_governance_activation_preflight(
                    GovernancePreflightRequest(
                        desired=desired,
                        observed=observed,
                        expected_repository_identity=REPOSITORY,
                        expected_branch=BRANCH,
                    )
                )
                self.assertEqual("abstain", decision.status)
                self.assertEqual(reason_code, decision.reason_code)

    def test_ruleset_and_merge_queue_must_support_final_sha_revalidation(self) -> None:
        cases = (
            (
                projection(),
                inventory(ruleset_feature_available=False),
                "RULESET_FEATURE_UNAVAILABLE",
            ),
            (
                projection(),
                inventory(merge_queue_feature_available=False),
                "MERGE_QUEUE_FEATURE_UNAVAILABLE",
            ),
            (
                projection(merge_queue_enabled=False),
                inventory(),
                "MERGE_QUEUE_NOT_ENABLED",
            ),
            (
                projection(require_final_sha_revalidation=False),
                inventory(),
                "FINAL_SHA_REVALIDATION_REQUIRED",
            ),
        )

        for desired, observed, reason_code in cases:
            with self.subTest(reason_code=reason_code):
                decision = evaluate_governance_activation_preflight(
                    GovernancePreflightRequest(
                        desired=desired,
                        observed=observed,
                        expected_repository_identity=REPOSITORY,
                        expected_branch=BRANCH,
                    )
                )
                self.assertEqual("abstain", decision.status)
                self.assertEqual(reason_code, decision.reason_code)


if __name__ == "__main__":
    unittest.main()
