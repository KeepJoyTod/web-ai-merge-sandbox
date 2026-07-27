"""Behavioral tests for the local, token-free command check runner."""

from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

from ai_merge_platform.verify.command import CheckSpec, run_check


class CheckRunnerTests(unittest.TestCase):
    def spec(self, code: str, **overrides: object) -> CheckSpec:
        values: dict[str, object] = {
            "argv": (sys.executable, "-c", code),
            "cwd": os.getcwd(),
            "timeout_seconds": 2.0,
            "output_limit_bytes": 4_096,
        }
        values.update(overrides)
        return CheckSpec(**values)

    def test_success_is_explicit_and_records_exit_and_output_size(self) -> None:
        result = run_check(self.spec("import sys; print('ok'); print('warn', file=sys.stderr)"))

        self.assertEqual(result.status, "success")
        self.assertIsNone(result.reason_code)
        self.assertEqual(result.exit_code, 0)
        self.assertGreaterEqual(result.output_bytes, len(b"ok\nwarn\n"))

    def test_nonzero_exit_is_an_explicit_failure(self) -> None:
        result = run_check(self.spec("raise SystemExit(7)"))

        self.assertEqual(result.status, "failure")
        self.assertEqual(result.reason_code, "nonzero_exit")
        self.assertEqual(result.exit_code, 7)

    def test_timeout_is_an_explicit_failure(self) -> None:
        result = run_check(
            self.spec(
                "import time; time.sleep(2)",
                timeout_seconds=0.05,
            )
        )

        self.assertEqual(result.status, "failure")
        self.assertEqual(result.reason_code, "timeout")

    def test_output_over_limit_is_an_explicit_failure(self) -> None:
        result = run_check(
            self.spec(
                "print('x' * 256)",
                output_limit_bytes=32,
            )
        )

        self.assertEqual(result.status, "failure")
        self.assertEqual(result.reason_code, "output_limit_exceeded")
        self.assertGreater(result.output_bytes, 32)

    def test_invalid_specs_fail_without_executing_a_process(self) -> None:
        invalid_specs = (
            self.spec("raise SystemExit(0)", argv=()),
            self.spec("raise SystemExit(0)", argv=(sys.executable, "")),
            self.spec("raise SystemExit(0)", cwd=""),
            self.spec("raise SystemExit(0)", timeout_seconds=0),
            self.spec("raise SystemExit(0)", output_limit_bytes=0),
        )

        for spec in invalid_specs:
            with self.subTest(spec=spec):
                result = run_check(spec)

                self.assertEqual(result.status, "failure")
                self.assertEqual(result.reason_code, "invalid_check_spec")
                self.assertIsNone(result.exit_code)

    def test_process_start_exception_is_an_explicit_failure(self) -> None:
        result = run_check(
            self.spec("raise SystemExit(0)", argv=("not-a-real-executable-for-ai-merge",))
        )

        self.assertEqual(result.status, "failure")
        self.assertEqual(result.reason_code, "execution_error")
        self.assertIsNone(result.exit_code)

    def test_child_environment_excludes_host_credentials_and_routing(self) -> None:
        forbidden = {
            "GITHUB_TOKEN": "test-token",
            "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "oidc-token",
            "AWS_SECRET_ACCESS_KEY": "cloud-secret",
            "HTTPS_PROXY": "http://proxy.internal:8080",
            "SSH_AUTH_SOCK": "/tmp/ssh-agent.sock",
            "HOME": "/host/home",
            "USERPROFILE": "C:\\Users\\host",
            "TMPDIR": "/host/tmp",
        }
        with patch.dict(os.environ, forbidden):
            result = run_check(
                self.spec(
                    "import os, sys; forbidden = "
                    "{'GITHUB_TOKEN', 'ACTIONS_ID_TOKEN_REQUEST_TOKEN', "
                    "'AWS_SECRET_ACCESS_KEY', 'HTTPS_PROXY', 'SSH_AUTH_SOCK', "
                    "'HOME', 'USERPROFILE', 'TMPDIR'}; "
                    "sys.exit(0 if forbidden.isdisjoint(os.environ) else 9)"
                )
            )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.exit_code, 0)


if __name__ == "__main__":
    unittest.main()
