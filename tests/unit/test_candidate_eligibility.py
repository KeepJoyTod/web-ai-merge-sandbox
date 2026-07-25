"""Behavioral tests for the fail-closed candidate eligibility boundary."""

from __future__ import annotations

import unittest

from ai_merge_platform.eligibility import (
    CandidateEligibilityInput,
    EligibilityReason,
    evaluate_candidate_eligibility,
)


def safe_input(**overrides: str) -> CandidateEligibilityInput:
    values = {
        "dependency_context": "complete",
        "scope_completeness": "complete",
        "custom_merge_driver": "absent",
        "history": "complete",
        "content": "complete",
        "preflight_status": "clean",
        "preflight_provenance": "trusted_isolated_ort",
    }
    values.update(overrides)
    return CandidateEligibilityInput(**values)


class CandidateEligibilityTests(unittest.TestCase):
    def test_all_complete_safe_and_trusted_inputs_are_eligible(self) -> None:
        decision = evaluate_candidate_eligibility(safe_input())

        self.assertTrue(decision.eligible)
        self.assertEqual(decision.reason_codes, ())

    def test_missing_or_unknown_input_fails_closed(self) -> None:
        missing = CandidateEligibilityInput(
            dependency_context="missing",
            scope_completeness="complete",
            custom_merge_driver="absent",
            history="complete",
            content="complete",
            preflight_status="clean",
            preflight_provenance="trusted_isolated_ort",
        )
        unknown = safe_input(history="unknown")

        self.assertEqual(
            evaluate_candidate_eligibility(missing).reason_codes,
            (EligibilityReason.DEPENDENCY_CONTEXT_MISSING,),
        )
        self.assertEqual(
            evaluate_candidate_eligibility(unknown).reason_codes,
            (EligibilityReason.HISTORY_UNKNOWN,),
        )
        self.assertEqual(
            evaluate_candidate_eligibility(None).reason_codes,
            (EligibilityReason.INVALID_INPUT,),
        )

    def test_each_evidence_dimension_rejects_missing_or_unknown_state(self) -> None:
        unsafe_states = {
            "dependency_context": ("missing", "unknown"),
            "scope_completeness": ("missing", "unknown"),
            "custom_merge_driver": ("missing", "unknown"),
            "history": ("missing", "unknown"),
            "content": ("missing", "unknown"),
            "preflight_status": ("missing", "unknown"),
            "preflight_provenance": ("missing", "unknown"),
        }

        for field, states in unsafe_states.items():
            for state in states:
                with self.subTest(field=field, state=state):
                    self.assertFalse(
                        evaluate_candidate_eligibility(safe_input(**{field: state})).eligible
                    )

    def test_incomplete_scope_and_dependency_context_are_ineligible(self) -> None:
        decision = evaluate_candidate_eligibility(
            safe_input(dependency_context="partial", scope_completeness="partial")
        )

        self.assertFalse(decision.eligible)
        self.assertEqual(
            decision.reason_codes,
            (
                EligibilityReason.DEPENDENCY_CONTEXT_INCOMPLETE,
                EligibilityReason.SCOPE_INCOMPLETE,
            ),
        )

    def test_custom_merge_driver_history_truncation_and_content_exclusion_are_ineligible(self) -> None:
        decision = evaluate_candidate_eligibility(
            safe_input(
                custom_merge_driver="detected",
                history="truncated",
                content="excluded",
            )
        )

        self.assertFalse(decision.eligible)
        self.assertEqual(
            decision.reason_codes,
            (
                EligibilityReason.CUSTOM_MERGE_DRIVER,
                EligibilityReason.HISTORY_TRUNCATED,
                EligibilityReason.CONTENT_EXCLUDED,
            ),
        )

    def test_preflight_conflict_or_untrusted_provenance_are_ineligible(self) -> None:
        decision = evaluate_candidate_eligibility(
            safe_input(
                preflight_status="conflicted",
                preflight_provenance="unverified",
            )
        )

        self.assertFalse(decision.eligible)
        self.assertEqual(
            decision.reason_codes,
            (
                EligibilityReason.PREFLIGHT_NOT_CLEAN,
                EligibilityReason.PREFLIGHT_PROVENANCE_UNTRUSTED,
            ),
        )

    def test_unsafe_or_unsupported_statuses_are_ineligible(self) -> None:
        decision = evaluate_candidate_eligibility(
            safe_input(
                dependency_context="unsafe",
                scope_completeness="unknown",
                custom_merge_driver="unknown",
                history="unsupported",
                content="binary",
                preflight_status="unknown",
                preflight_provenance="unknown",
            )
        )

        self.assertFalse(decision.eligible)
        self.assertEqual(
            decision.reason_codes,
            (
                EligibilityReason.DEPENDENCY_CONTEXT_UNSAFE,
                EligibilityReason.SCOPE_UNKNOWN,
                EligibilityReason.CUSTOM_MERGE_DRIVER_UNKNOWN,
                EligibilityReason.HISTORY_UNSAFE,
                EligibilityReason.CONTENT_UNSAFE,
                EligibilityReason.PREFLIGHT_NOT_CLEAN,
                EligibilityReason.PREFLIGHT_PROVENANCE_UNTRUSTED,
            ),
        )


if __name__ == "__main__":
    unittest.main()
