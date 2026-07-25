"""Behavioral tests for the fail-closed AI merge policy boundary."""

from __future__ import annotations

import unittest

from ai_merge_platform.policy import (
    PolicyError,
    RunMode,
    StopSignal,
    decide_mode,
    is_r0_eligible,
    load_policy,
)


VALID_POLICY = """
schema_version = 1
policy_revision = "2026-07-23.r0"
mode = "r0_canary"

[r0]
allowlist = ["docs/**", "tests/fixtures/**"]
denylist = [".github/**", "**/*.lock", "docs/private/**"]
"""


class PolicyLoadingTests(unittest.TestCase):
    def test_loads_supported_schema_and_preserves_revision(self) -> None:
        policy = load_policy(VALID_POLICY)

        self.assertEqual(policy.schema_version, 1)
        self.assertEqual(policy.policy_revision, "2026-07-23.r0")
        self.assertEqual(policy.mode, RunMode.R0_CANARY)

    def test_rejects_unsupported_schema_version(self) -> None:
        with self.assertRaisesRegex(PolicyError, "schema_version"):
            load_policy(VALID_POLICY.replace("schema_version = 1", "schema_version = 2"))

    def test_rejects_unknown_top_level_field(self) -> None:
        with self.assertRaisesRegex(PolicyError, "unknown"):
            load_policy(VALID_POLICY + "\nunsafe_override = true\n")

    def test_rejects_unknown_r0_field(self) -> None:
        with self.assertRaisesRegex(PolicyError, "unknown"):
            load_policy(VALID_POLICY.replace('denylist = [".github/**", "**/*.lock", "docs/private/**"]', 'denylist = [".github/**", "**/*.lock", "docs/private/**"]\nextra_path = "src/**"'))

    def test_rejects_missing_required_field(self) -> None:
        with self.assertRaisesRegex(PolicyError, "policy_revision"):
            load_policy(VALID_POLICY.replace('policy_revision = "2026-07-23.r0"\n', ""))

    def test_rejects_unknown_mode(self) -> None:
        with self.assertRaisesRegex(PolicyError, "mode"):
            load_policy(VALID_POLICY.replace('mode = "r0_canary"', 'mode = "auto_merge_everything"'))


class ModeDecisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = load_policy(VALID_POLICY)

    def test_all_documented_modes_load(self) -> None:
        for expected in RunMode:
            with self.subTest(mode=expected.value):
                policy = load_policy(
                    VALID_POLICY.replace('mode = "r0_canary"', f'mode = "{expected.value}"')
                )
                self.assertEqual(policy.mode, expected)

    def test_no_stop_retains_configured_mode(self) -> None:
        decision = decide_mode(self.policy, StopSignal.NONE)

        self.assertEqual(decision.mode, RunMode.R0_CANARY)
        self.assertEqual(decision.reason_code, "configured_mode")

    def test_hard_stop_forces_disabled(self) -> None:
        decision = decide_mode(self.policy, StopSignal.HARD_STOP)

        self.assertEqual(decision.mode, RunMode.DISABLED)
        self.assertEqual(decision.reason_code, "hard_stop")

    def test_quality_stop_downgrades_to_advisory(self) -> None:
        decision = decide_mode(self.policy, StopSignal.QUALITY_STOP)

        self.assertEqual(decision.mode, RunMode.ADVISORY)
        self.assertEqual(decision.reason_code, "quality_stop")

    def test_unknown_stop_fails_closed_to_disabled(self) -> None:
        decision = decide_mode(self.policy, "untrusted_stop")

        self.assertEqual(decision.mode, RunMode.DISABLED)
        self.assertEqual(decision.reason_code, "unknown_stop")


class R0EligibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = load_policy(VALID_POLICY)

    def test_allows_only_allowlisted_paths(self) -> None:
        self.assertTrue(is_r0_eligible(self.policy, ["docs/guide.md", "tests/fixtures/sample.json"]))

    def test_rejects_path_outside_allowlist(self) -> None:
        self.assertFalse(is_r0_eligible(self.policy, ["src/service.py"]))

    def test_denylist_overrides_allowlist(self) -> None:
        self.assertFalse(is_r0_eligible(self.policy, ["docs/private/runbook.md"]))
        self.assertFalse(is_r0_eligible(self.policy, ["docs/package.lock"]))

    def test_empty_or_unsafe_path_fails_closed(self) -> None:
        self.assertFalse(is_r0_eligible(self.policy, []))
        self.assertFalse(is_r0_eligible(self.policy, ["../docs/guide.md"]))
        self.assertFalse(is_r0_eligible(self.policy, ["C:/repo/docs/guide.md"]))


if __name__ == "__main__":
    unittest.main()
