"""Regression tests for the token-free Git subprocess environment."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from ai_merge_platform.verify.worktree import _read_only_environment, _run_git


class WorktreeEnvironmentTests(unittest.TestCase):
    def test_git_environment_drops_host_credentials_routing_and_home(self) -> None:
        host_environment = {
            "PATH": "/verified/tools",
            "LANG": "C.UTF-8",
            "GITHUB_TOKEN": "not-a-real-token",
            "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "not-a-real-oidc-token",
            "AWS_SECRET_ACCESS_KEY": "not-a-real-cloud-secret",
            "HTTPS_PROXY": "http://proxy.internal:8080",
            "SSH_AUTH_SOCK": "/tmp/ssh-agent.sock",
            "HOME": "/host/home",
            "USERPROFILE": "C:\\Users\\host",
            "TMPDIR": "/host/tmp",
            "GIT_CONFIG_GLOBAL": "/host/.gitconfig",
        }
        with patch.dict(os.environ, host_environment, clear=True):
            environment = _read_only_environment()

        self.assertEqual(
            environment,
            {
                "PATH": "/verified/tools",
                "LANG": "C.UTF-8",
                "GIT_TERMINAL_PROMPT": "0",
            },
        )

    def test_git_subprocess_is_noninteractive_and_time_bounded(self) -> None:
        completed = subprocess.CompletedProcess(
            args=["git", "status"], returncode=0, stdout=b"", stderr=b""
        )
        with patch(
            "ai_merge_platform.verify.worktree.subprocess.run",
            return_value=completed,
        ) as run:
            result = _run_git(
                ("status",),
                environment={"PATH": "/verified/tools", "GIT_TERMINAL_PROMPT": "0"},
                hooks_path=Path("hooks"),
            )

        self.assertEqual(0, result.returncode)
        self.assertEqual(30, run.call_args.kwargs["timeout"])
        self.assertIs(subprocess.DEVNULL, run.call_args.kwargs["stdin"])
        self.assertFalse(run.call_args.kwargs["shell"])
        self.assertEqual("0", run.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"])


if __name__ == "__main__":
    unittest.main()
