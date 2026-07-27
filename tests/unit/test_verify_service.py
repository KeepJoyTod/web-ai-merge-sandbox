"""RED behavioral tests for the fail-closed isolated verifier service.

The applier and check runner are fakes.  These tests must remain independent
of GitHub, credentials, network, a real repository, and subprocess execution.
"""

from __future__ import annotations

from dataclasses import replace
import os
import unittest

from ai_merge_platform.contracts import CandidateRecord, Revision, sha256_hex
from ai_merge_platform.verify.contracts import (
    CheckResult,
    PatchApplicationResult,
    VerificationCheck,
    VerificationContext,
)
from ai_merge_platform.verify.service import verify_candidate


BASE = Revision(commit="a" * 40, tree="b" * 40)
LEFT = Revision(commit="c" * 40, tree="d" * 40)
RIGHT = Revision(commit="e" * 40, tree="f" * 40)
EVIDENCE_DIGEST = "5" * 64
INTENT_DIGEST = "4" * 64
POLICY_DIGEST = "3" * 64
OBSERVED_TREE = "7" * 40
PATCH = (
    "diff --git a/docs/example.txt b/docs/example.txt\n"
    "--- a/docs/example.txt\n"
    "+++ b/docs/example.txt\n"
    "@@ -1 +1 @@\n"
    "-old\n"
    "+new\n"
)


class FakeIsolatedPatchApplier:
    """Records the candidate and returns the caller-selected isolated result."""

    def __init__(self, result: PatchApplicationResult) -> None:
        self.result = result
        self.calls: list[CandidateRecord] = []

    def apply(self, candidate: CandidateRecord) -> PatchApplicationResult:
        self.calls.append(candidate)
        return self.result


class FakeCheckRunner:
    """Returns explicit check outcomes for policy-frozen check specifications."""

    def __init__(self, results: dict[str, CheckResult]) -> None:
        self.results = results
        self.calls: list[VerificationCheck] = []

    def run(self, check: VerificationCheck) -> CheckResult | None:
        self.calls.append(check)
        return self.results.get(check.name)


def candidate() -> CandidateRecord:
    return CandidateRecord.from_dict(
        {
            "schema_version": "v1",
            "decision": "candidate",
            "base": {"commit": BASE.commit, "tree": BASE.tree},
            "left": {"commit": LEFT.commit, "tree": LEFT.tree},
            "right": {"commit": RIGHT.commit, "tree": RIGHT.tree},
            "evidence_manifest_digest": EVIDENCE_DIGEST,
            "intent_digest": INTENT_DIGEST,
            "policy_digest": POLICY_DIGEST,
            "preimage_tree": LEFT.tree,
            "claimed_result_tree": "8" * 40,
            "patch_format": "unified-diff",
            "patch": PATCH,
            "patch_sha256": sha256_hex(PATCH.encode("utf-8")),
        }
    )


def required_check(name: str = "unit") -> VerificationCheck:
    return VerificationCheck(
        name=name,
        argv=("trusted-check", "--verify"),
        cwd=os.getcwd(),
        timeout_seconds=30.0,
        output_limit_bytes=4_096,
    )


def context(**overrides: object) -> VerificationContext:
    values: dict[str, object] = {
        "candidate": candidate(),
        "left_tree": LEFT.tree,
        "required_checks": (required_check(),),
        "trusted_producer": "local-isolated-verifier",
    }
    values.update(overrides)
    return VerificationContext(**values)


class VerifyCandidateServiceTests(unittest.TestCase):
    def assert_failure_report(
        self, report: object, reason_code: str, *, claimed_tree: str = "8" * 40
    ) -> None:
        self.assertEqual(report.status, "failure")
        self.assertEqual(report.reason_code, reason_code)
        self.assertEqual(report.claimed_result_tree, claimed_tree)
        self.assertIsNone(report.observed_result_tree)

    def test_preimage_tree_mismatch_fails_before_apply_or_checks(self) -> None:
        applier = FakeIsolatedPatchApplier(
            PatchApplicationResult(success=True, observed_result_tree=OBSERVED_TREE, reason_code=None)
        )
        runner = FakeCheckRunner({"unit": CheckResult(status="success", reason_code=None)})
        malformed_candidate = replace(candidate(), preimage_tree="9" * 40)

        report = verify_candidate(
            context(candidate=malformed_candidate), applier=applier, runner=runner
        )

        self.assert_failure_report(report, "PREIMAGE_TREE_MISMATCH")
        self.assertEqual(applier.calls, [])
        self.assertEqual(runner.calls, [])

    def test_apply_failure_is_an_explicit_failure_report(self) -> None:
        applier = FakeIsolatedPatchApplier(
            PatchApplicationResult(success=False, observed_result_tree=None, reason_code="GIT_APPLY_FAILED")
        )
        runner = FakeCheckRunner({"unit": CheckResult(status="success", reason_code=None)})

        report = verify_candidate(context(), applier=applier, runner=runner)

        self.assert_failure_report(report, "PATCH_APPLY_FAILED")
        self.assertEqual(len(applier.calls), 1)
        self.assertEqual(runner.calls, [])

    def test_missing_observed_tree_fails_and_never_uses_claimed_tree(self) -> None:
        applier = FakeIsolatedPatchApplier(
            PatchApplicationResult(success=True, observed_result_tree=None, reason_code=None)
        )
        runner = FakeCheckRunner({"unit": CheckResult(status="success", reason_code=None)})

        report = verify_candidate(context(), applier=applier, runner=runner)

        self.assert_failure_report(report, "OBSERVED_RESULT_TREE_MISSING")
        self.assertNotEqual(report.observed_result_tree, report.claimed_result_tree)
        self.assertEqual(runner.calls, [])

    def test_missing_required_check_result_is_a_failure(self) -> None:
        applier = FakeIsolatedPatchApplier(
            PatchApplicationResult(success=True, observed_result_tree=OBSERVED_TREE, reason_code=None)
        )
        runner = FakeCheckRunner({})

        report = verify_candidate(context(), applier=applier, runner=runner)

        self.assertEqual(report.status, "failure")
        self.assertEqual(report.reason_code, "REQUIRED_CHECK_MISSING")
        self.assertEqual(report.observed_result_tree, OBSERVED_TREE)
        self.assertEqual(len(runner.calls), 1)

    def test_failed_or_timed_out_required_check_is_a_failure(self) -> None:
        cases = {
            "failed": CheckResult(status="failure", reason_code="nonzero_exit"),
            "timed_out": CheckResult(status="failure", reason_code="timeout"),
        }

        for name, check_result in cases.items():
            with self.subTest(name=name):
                applier = FakeIsolatedPatchApplier(
                    PatchApplicationResult(
                        success=True,
                        observed_result_tree=OBSERVED_TREE,
                        reason_code=None,
                    )
                )
                runner = FakeCheckRunner({"unit": check_result})

                report = verify_candidate(context(), applier=applier, runner=runner)

                self.assertEqual(report.status, "failure")
                self.assertEqual(
                    report.reason_code,
                    "CHECK_TIMEOUT" if name == "timed_out" else "CHECK_FAILED",
                )
                self.assertEqual(report.observed_result_tree, OBSERVED_TREE)

    def test_only_explicit_apply_and_all_check_successes_produce_success(self) -> None:
        applier = FakeIsolatedPatchApplier(
            PatchApplicationResult(success=True, observed_result_tree=OBSERVED_TREE, reason_code=None)
        )
        runner = FakeCheckRunner(
            {
                "unit": CheckResult(status="success", reason_code=None),
                "security": CheckResult(status="success", reason_code=None),
            }
        )

        report = verify_candidate(
            context(required_checks=(required_check("unit"), required_check("security"))),
            applier=applier,
            runner=runner,
        )

        self.assertEqual(report.status, "success")
        self.assertIsNone(report.reason_code)
        self.assertEqual(report.claimed_result_tree, "8" * 40)
        self.assertEqual(report.observed_result_tree, OBSERVED_TREE)
        self.assertNotEqual(report.observed_result_tree, report.claimed_result_tree)
        self.assertEqual([check.name for check in runner.calls], ["unit", "security"])


if __name__ == "__main__":
    unittest.main()
