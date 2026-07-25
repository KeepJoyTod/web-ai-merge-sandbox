"""Contracts for the cross-platform AI Merge verification runner."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from tools.test_runner import TARGETS, resolve_plan, run_target


class _TimeoutProcess:
    pid = 4242

    def wait(self, timeout: float | None = None) -> int:
        raise subprocess.TimeoutExpired(["python", "-m", "unittest"], timeout)


class _SuccessProcess:
    pid = 4243

    def wait(self, timeout: float | None = None) -> int:
        return 0


class TestRunnerTests(unittest.TestCase):
    def test_verify_expands_to_the_fixed_fail_fast_order(self) -> None:
        self.assertEqual(
            ("secret-scan", "test-unit", "test-bundle", "test-integration"),
            tuple(spec.name for spec in resolve_plan("verify")),
        )

    def test_secret_scan_is_redacted_and_drops_host_credentials(self) -> None:
        captured: dict[str, object] = {}

        def factory(*args: object, **kwargs: object) -> _SuccessProcess:
            captured["args"] = args
            captured["kwargs"] = kwargs
            return _SuccessProcess()

        with patch.dict(
            os.environ,
            {
                "PATH": "/verified/tools",
                "SYSTEMROOT": "C:\\Windows",
                "GITHUB_TOKEN": "not-a-real-token",
                "HTTPS_PROXY": "http://proxy.invalid",
            },
            clear=True,
        ):
            status = run_target(
                TARGETS["secret-scan"],
                process_factory=factory,
                executable_resolver=lambda _: "gitleaks-test",
            )

        self.assertEqual(0, status)
        command = captured["args"][0]
        self.assertEqual("gitleaks-test", command[0])
        self.assertIn("--redact=100", command)
        self.assertIn("--no-banner", command)
        self.assertIn("--no-color", command)
        self.assertNotIn("--verbose", command)
        environment = captured["kwargs"]["env"]
        self.assertNotIn("GITHUB_TOKEN", environment)
        self.assertNotIn("HTTPS_PROXY", environment)
        self.assertEqual("0", environment["GIT_TERMINAL_PROMPT"])

    def test_timeout_terminates_the_process_tree_and_returns_124(self) -> None:
        process = _TimeoutProcess()
        captured: dict[str, object] = {}

        def factory(*args: object, **kwargs: object) -> _TimeoutProcess:
            captured["args"] = args
            captured["kwargs"] = kwargs
            return process

        with patch("tools.test_runner._terminate_process_tree") as terminate:
            status = run_target(
                TARGETS["test-unit"],
                process_factory=factory,
                python_executable="python-test",
            )

        self.assertEqual(124, status)
        terminate.assert_called_once_with(process)
        command = captured["args"][0]
        self.assertEqual("python-test", command[0])
        environment = captured["kwargs"]["env"]
        self.assertEqual("1", environment["PYTHONDONTWRITEBYTECODE"])
        self.assertEqual("1", environment["PYTHONUTF8"])
        self.assertEqual("0", environment["GIT_TERMINAL_PROMPT"])

    def test_makefile_is_only_a_thin_delegate_to_the_runner(self) -> None:
        makefile = Path(__file__).resolve().parents[2] / "Makefile"
        content = makefile.read_text(encoding="utf-8")

        self.assertIn("tools/test_runner.py", content)
        self.assertNotIn("-m unittest", content)


if __name__ == "__main__":
    unittest.main()
