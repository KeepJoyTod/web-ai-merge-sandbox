"""Behavioral tests for deterministic candidate source selection."""

from __future__ import annotations

from dataclasses import replace
import unittest

from ai_merge_platform.candidates.contracts import CandidateSelectionRequest
from ai_merge_platform.candidates.git_baseline import (
    GitBaselineError,
    GitBaselineRequest,
    GitBaselineResult,
)
from ai_merge_platform.candidates.service import select_candidate
from ai_merge_platform.contracts import CandidateRecord, Revision, sha256_hex
from ai_merge_platform.model.service import propose
from tests.unit.test_model_service import (
    BASE,
    LEFT,
    NOW,
    PATCH,
    RIGHT,
    FakeTransport,
    candidate_response,
    safe_context,
)


class FakeBaseline:
    def __init__(self, outcome: GitBaselineResult | BaseException) -> None:
        self.outcome = outcome
        self.calls: list[GitBaselineRequest] = []

    def __call__(self, request: GitBaselineRequest) -> GitBaselineResult:
        self.calls.append(request)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def baseline_result(*, status: str, patch: str | None = None) -> GitBaselineResult:
    return GitBaselineResult(
        base=BASE,
        left=LEFT,
        right=RIGHT,
        status=status,
        result_tree_oid="1" * 40,
        result_patch=patch,
        conflict_records=(),
        conflict_types=(),
        conflicted_paths=(),
        git_version="git version 2.55.0",
        strategy="ort",
        strategy_options=("diff-algorithm=histogram",),
        configuration_mode="isolated_empty_repository_config",
        exit_code=0 if status == "clean" else 1,
        execution_mode="isolated_temporary_object_database",
    )


def selection_request(**overrides: object) -> CandidateSelectionRequest:
    values: dict[str, object] = {
        "git_request": GitBaselineRequest(
            repo="D:/fixture/repository",
            base=BASE.commit,
            left=LEFT.commit,
            right=RIGHT.commit,
            strategy_options=("diff-algorithm=histogram",),
        ),
        "proposal_context": safe_context(),
        "now": NOW,
    }
    values.update(overrides)
    return CandidateSelectionRequest(**values)


class CandidateSelectionTests(unittest.TestCase):
    def test_clean_git_patch_is_selected_without_attempting_later_sources(self) -> None:
        baseline = FakeBaseline(baseline_result(status="clean", patch=PATCH))
        transport = FakeTransport(candidate_response())

        result = select_candidate(
            selection_request(),
            git_baseline=baseline,
            model_proposer=propose,
            transport=transport,
        )

        self.assertEqual("git", result.source)
        self.assertEqual("candidate", result.record.decision)
        self.assertEqual(LEFT.tree, result.input_tree)
        self.assertEqual("1" * 40, result.claimed_result_tree)
        self.assertEqual(("git",), tuple(item.source for item in result.attempts))
        self.assertEqual("selected", result.attempts[0].outcome)
        self.assertEqual([], transport.calls)

    def test_git_failure_abstains_without_model_fallback(self) -> None:
        baseline = FakeBaseline(GitBaselineError("missing object"))
        transport = FakeTransport(candidate_response())

        result = select_candidate(
            selection_request(),
            git_baseline=baseline,
            model_proposer=propose,
            transport=transport,
        )

        self.assertEqual("abstain", result.source)
        self.assertEqual("abstain", result.record.decision)
        self.assertEqual("git_baseline_unavailable", result.record.reason_code)
        self.assertEqual(("git",), tuple(item.source for item in result.attempts))
        self.assertEqual([], transport.calls)

    def test_conflict_traces_disabled_mergiraf_then_selects_bound_model_patch(self) -> None:
        baseline = FakeBaseline(baseline_result(status="conflicted"))
        transport = FakeTransport(candidate_response())

        result = select_candidate(
            selection_request(),
            git_baseline=baseline,
            model_proposer=propose,
            transport=transport,
        )

        self.assertEqual("model", result.source)
        self.assertEqual("candidate", result.record.decision)
        self.assertEqual(("git", "mergiraf", "model"), tuple(item.source for item in result.attempts))
        self.assertEqual("unavailable", result.attempts[1].outcome)
        self.assertEqual(("mergiraf_disabled_legal",), result.attempts[1].reason_codes)
        self.assertEqual(1, len(transport.calls))

    def test_invalid_git_patch_abstains_instead_of_calling_model(self) -> None:
        unsafe_patch = PATCH.replace("docs/example.txt", "src/outside.py")
        baseline = FakeBaseline(baseline_result(status="clean", patch=unsafe_patch))
        transport = FakeTransport(candidate_response())

        result = select_candidate(
            selection_request(),
            git_baseline=baseline,
            model_proposer=propose,
            transport=transport,
        )

        self.assertEqual("abstain", result.source)
        self.assertEqual("git_patch_invalid", result.record.reason_code)
        self.assertEqual([], transport.calls)

    def test_model_abstention_is_preserved_in_the_trace(self) -> None:
        baseline = FakeBaseline(baseline_result(status="conflicted"))
        transport = FakeTransport('{"decision":"abstain","reason_code":"needs_owner"}')

        result = select_candidate(
            selection_request(),
            git_baseline=baseline,
            model_proposer=propose,
            transport=transport,
        )

        self.assertEqual("abstain", result.source)
        self.assertEqual("model_abstained", result.record.reason_code)
        self.assertEqual("abstained", result.attempts[-1].outcome)
        self.assertEqual(("model_abstained",), result.attempts[-1].reason_codes)
        self.assertIn("model_abstained", result.risk_codes)

    def test_same_input_has_a_repeatable_selection_record(self) -> None:
        baseline = FakeBaseline(baseline_result(status="clean", patch=PATCH))
        request = selection_request()

        first = select_candidate(request, git_baseline=baseline)
        second = select_candidate(request, git_baseline=baseline)

        self.assertEqual(first, second)
        self.assertEqual(2, len(baseline.calls))


if __name__ == "__main__":
    unittest.main()
