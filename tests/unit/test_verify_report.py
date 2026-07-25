"""RED contracts for the immutable AI-merge verification report.

The report is a data-only hand-off between an isolated verifier and the
approval gate.  These tests deliberately exercise no repository, network,
subprocess, path, raw log, or credential boundary.
"""

from __future__ import annotations

from dataclasses import replace
import inspect
import unittest

from ai_merge_platform.contracts import CandidateRecord, Revision, sha256_hex
from ai_merge_platform.verify.contracts import (
    CandidateVerificationReport,
    CheckResult,
    VerificationCheck,
    VerificationContext,
)
from ai_merge_platform.verify.report import (
    ArtifactSummary,
    CheckReceipt,
    VerificationReportError,
    build_verification_report,
)


BASE = Revision(commit="a" * 40, tree="b" * 40)
LEFT = Revision(commit="c" * 40, tree="d" * 40)
RIGHT = Revision(commit="e" * 40, tree="f" * 40)
CLAIMED_TREE = "8" * 40
OBSERVED_TREE = CLAIMED_TREE
EVIDENCE_DIGEST = "5" * 64
INTENT_DIGEST = "4" * 64
POLICY_DIGEST = "3" * 64
RUNNER_PROFILE_DIGEST = "2" * 64
OUTPUT_DIGEST = "1" * 64
JUNIT_DIGEST = "9" * 64
SARIF_DIGEST = "0" * 64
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
        "evidence_manifest_digest": EVIDENCE_DIGEST,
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


def context(**overrides: object) -> VerificationContext:
    values: dict[str, object] = {
        "candidate": candidate(),
        "left_tree": LEFT.tree,
        "required_checks": (
            VerificationCheck("unit", ("make", "unit-test"), ".", 60, 1024),
            VerificationCheck("security", ("make", "security-check"), ".", 60, 1024),
        ),
        "trusted_producer": "isolated-default-deny-runner",
    }
    values.update(overrides)
    return VerificationContext(**values)


def verification(**overrides: object) -> CandidateVerificationReport:
    values: dict[str, object] = {
        "status": "success",
        "reason_code": None,
        "claimed_result_tree": CLAIMED_TREE,
        "observed_result_tree": OBSERVED_TREE,
        "check_results": (
            CheckResult("success", None),
            CheckResult("success", None),
        ),
        "trusted_producer": "isolated-default-deny-runner",
    }
    values.update(overrides)
    return CandidateVerificationReport(**values)


def receipts(*, status: str = "success", reason_code: str | None = None) -> tuple[CheckReceipt, ...]:
    return (
        CheckReceipt("unit", status, reason_code, 12, OUTPUT_DIGEST, 512),
        CheckReceipt("security", status, reason_code, 18, OUTPUT_DIGEST, 768),
    )


def artifacts(
    *,
    sarif_severity: str = "none",
    junit_failures: int = 0,
    junit_errors: int = 0,
    junit_skipped: int = 0,
) -> tuple[ArtifactSummary, ...]:
    return (
        ArtifactSummary(
            kind="junit",
            digest=JUNIT_DIGEST,
            size_bytes=256,
            sarif_highest_severity="none",
            junit_tests=12,
            junit_failures=junit_failures,
            junit_errors=junit_errors,
            junit_skipped=junit_skipped,
        ),
        ArtifactSummary(
            kind="sarif",
            digest=SARIF_DIGEST,
            size_bytes=384,
            sarif_highest_severity=sarif_severity,
            junit_tests=0,
            junit_failures=0,
            junit_errors=0,
            junit_skipped=0,
        ),
    )


def build(**overrides: object):
    values: dict[str, object] = {
        "repository_identity": "KeepJoyTod/web",
        "evidence_artifact_digest": EVIDENCE_DIGEST,
        "runner_profile_digest": RUNNER_PROFILE_DIGEST,
        "tool_versions": {"git": "2.45.0", "python": "3.12.9"},
        "check_receipts": receipts(),
        "artifacts": artifacts(),
        "required_artifact_kinds": ("junit", "sarif"),
    }
    values.update(overrides)
    return build_verification_report(context(), verification(), **values)


class VerificationReportTests(unittest.TestCase):
    def test_success_report_has_deterministic_canonical_digest(self) -> None:
        first = build()
        second = build(
            tool_versions={"python": "3.12.9", "git": "2.45.0"},
            required_artifact_kinds=("sarif", "junit"),
        )

        self.assertEqual("success", first.status)
        self.assertIsNone(first.reason_code)
        self.assertEqual(OBSERVED_TREE, first.observed_result_tree)
        self.assertEqual(first.digest, second.digest)
        self.assertEqual(64, len(first.digest))
        self.assertTrue(all(char in "0123456789abcdef" for char in first.digest))

    def test_identity_and_candidate_binding_errors_raise(self) -> None:
        cases = {
            "repository_identity": {"repository_identity": ""},
            "evidence_digest": {"evidence_artifact_digest": "6" * 64},
            "base_schema": {"candidate": replace(candidate(), base=Revision("not-an-oid", BASE.tree))},
            "left_tree": {"candidate": replace(candidate(), left=Revision(LEFT.commit, "6" * 40))},
            "right_schema": {"candidate": replace(candidate(), right=Revision(RIGHT.commit, "not-an-oid"))},
            "intent_schema": {"candidate": replace(candidate(), intent_digest="not-a-digest")},
            "policy_schema": {"candidate": replace(candidate(), policy_digest="not-a-digest")},
            "claimed_tree": {"verification": verification(claimed_result_tree="6" * 40)},
            "observed_tree": {"verification": verification(observed_result_tree=None)},
            "producer": {"verification": verification(trusted_producer="other-runner")},
        }

        for name, changes in cases.items():
            with self.subTest(name=name):
                local_context = context(candidate=changes.get("candidate", candidate()))
                local_verification = changes.get("verification", verification())
                kwargs: dict[str, object] = {
                    "repository_identity": "KeepJoyTod/web",
                    "evidence_artifact_digest": EVIDENCE_DIGEST,
                    "runner_profile_digest": RUNNER_PROFILE_DIGEST,
                    "tool_versions": {"git": "2.45.0"},
                    "check_receipts": receipts(),
                    "artifacts": artifacts(),
                    "required_artifact_kinds": ("junit", "sarif"),
                }
                kwargs.update({key: value for key, value in changes.items() if key not in {"candidate", "verification"}})
                with self.assertRaises(VerificationReportError):
                    build_verification_report(local_context, local_verification, **kwargs)

    def test_missing_or_duplicate_receipts_are_rejected_and_non_success_receipts_fail_closed(self) -> None:
        cases = {
            "failed": receipts(status="failure", reason_code="nonzero_exit"),
            "timeout": receipts(status="failure", reason_code="timeout"),
            "skipped": receipts(status="skipped", reason_code="policy_skip"),
        }

        for name, check_receipts in cases.items():
            with self.subTest(name=name):
                report = build(check_receipts=check_receipts)
                self.assertEqual("failure", report.status)
                self.assertIsInstance(report.reason_code, str)
                self.assertEqual(report.reason_code, build(check_receipts=check_receipts).reason_code)

        for name, check_receipts in {
            "missing": receipts()[:1],
            "duplicate": receipts() + (receipts()[0],),
        }.items():
            with self.subTest(name=name):
                with self.assertRaises(VerificationReportError):
                    build(check_receipts=check_receipts)

    def test_verifier_failure_is_preserved_as_a_failure_report(self) -> None:
        report = build_verification_report(
            context(),
            verification(status="failure", reason_code="CHECK_FAILED"),
            repository_identity="KeepJoyTod/web",
            evidence_artifact_digest=EVIDENCE_DIGEST,
            runner_profile_digest=RUNNER_PROFILE_DIGEST,
            tool_versions={"git": "2.45.0"},
            check_receipts=receipts(),
            artifacts=artifacts(),
            required_artifact_kinds=("junit", "sarif"),
        )

        self.assertEqual("failure", report.status)
        self.assertIsInstance(report.reason_code, str)
        self.assertEqual(report.reason_code, build_verification_report(
            context(),
            verification(status="failure", reason_code="CHECK_FAILED"),
            repository_identity="KeepJoyTod/web",
            evidence_artifact_digest=EVIDENCE_DIGEST,
            runner_profile_digest=RUNNER_PROFILE_DIGEST,
            tool_versions={"git": "2.45.0"},
            check_receipts=receipts(),
            artifacts=artifacts(),
            required_artifact_kinds=("junit", "sarif"),
        ).reason_code)

    def test_sarif_high_or_critical_and_junit_nonpassing_results_fail(self) -> None:
        cases = {
            "sarif_high": artifacts(sarif_severity="high"),
            "sarif_critical": artifacts(sarif_severity="critical"),
            "junit_failure": artifacts(junit_failures=1),
            "junit_error": artifacts(junit_errors=1),
            "junit_skipped": artifacts(junit_skipped=1),
        }

        for name, summary in cases.items():
            with self.subTest(name=name):
                report = build(artifacts=summary)
                self.assertEqual("failure", report.status)
                self.assertIsInstance(report.reason_code, str)
                self.assertEqual(report.reason_code, build(artifacts=summary).reason_code)

    def test_summary_schema_digest_size_and_required_kind_errors_raise(self) -> None:
        malformed_digest = ArtifactSummary(
            "junit", "not-a-digest", 1, None, 1, 0, 0, 0
        )
        malformed_size = ArtifactSummary("junit", JUNIT_DIGEST, -1, None, 1, 0, 0, 0)
        duplicate_kind = (artifacts()[0], artifacts()[0])

        for name, kwargs in {
            "digest": {"artifacts": (malformed_digest, artifacts()[1])},
            "size": {"artifacts": (malformed_size, artifacts()[1])},
            "missing_kind": {"artifacts": artifacts()[:1]},
            "duplicate_kind": {"artifacts": duplicate_kind},
            "unknown_required_kind": {"required_artifact_kinds": ("junit", "sbom")},
        }.items():
            with self.subTest(name=name):
                with self.assertRaises(VerificationReportError):
                    build(**kwargs)

    def test_report_types_expose_no_raw_logs_paths_or_token_inputs_and_reject_unknown_fields(self) -> None:
        for contract in (CheckReceipt, ArtifactSummary):
            parameters = inspect.signature(contract).parameters
            self.assertFalse({"raw_output", "output_path", "path", "token", "access_token"} & set(parameters))

        with self.assertRaises(TypeError):
            CheckReceipt("unit", "success", None, 1, OUTPUT_DIGEST, 1, raw_output="secret")
        with self.assertRaises(TypeError):
            ArtifactSummary("junit", JUNIT_DIGEST, 1, None, 1, 0, 0, 0, token="secret")


if __name__ == "__main__":
    unittest.main()
