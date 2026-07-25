"""Pure, fail-closed contract tests for the default-deny runner profile."""

from __future__ import annotations

from copy import deepcopy
import re
import unittest

from ai_merge_platform.runner import (
    RunnerCommandPolicy,
    RunnerProfile,
    RunnerProfileError,
)


IMAGE = "registry.internal.example/ai-merge/verify@sha256:" + "a" * 64


def valid_command_policy() -> dict[str, object]:
    return {
        "schema_version": "v1",
        "policy_id": "ai-merge-verify-v1",
        "commands": {
            "verify-static": ["make", "verify-static"],
            "api-test-collect": ["make", "api-test-collect"],
        },
    }


def valid_profile() -> dict[str, object]:
    return {
        "schema_version": "v1",
        "profile_id": "ai-merge-default-deny-v1",
        "image": IMAGE,
        "network_mode": "default-deny",
        "privileged": False,
        "read_only_root_filesystem": True,
        "capabilities_drop": ["ALL"],
        "environment": {},
        "secret_refs": [],
        "command_id": "verify-static",
        "resources": {
            "cpu_millis": 1000,
            "memory_bytes": 1_073_741_824,
            "pids_limit": 256,
        },
        "timeout_seconds": 900,
        "output_limit_bytes": 1_048_576,
    }


class RunnerProfileTests(unittest.TestCase):
    def test_valid_profile_projects_only_data_with_frozen_command(self) -> None:
        policy = RunnerCommandPolicy.from_dict(valid_command_policy())
        profile = RunnerProfile.from_dict(valid_profile(), command_policy=policy)

        self.assertEqual(profile.image, IMAGE)
        self.assertEqual(profile.command_argv, ("make", "verify-static"))
        self.assertRegex(profile.fingerprint, re.compile(r"^[0-9a-f]{64}$"))
        self.assertEqual(
            profile.as_manifest(),
            {
                "schema_version": "v1",
                "profile_id": "ai-merge-default-deny-v1",
                "image": IMAGE,
                "network_mode": "default-deny",
                "privileged": False,
                "read_only_root_filesystem": True,
                "capabilities_drop": ["ALL"],
                "environment": {},
                "secret_refs": [],
                "command_id": "verify-static",
                "command_argv": ["make", "verify-static"],
                "resources": {
                    "cpu_millis": 1000,
                    "memory_bytes": 1_073_741_824,
                    "pids_limit": 256,
                },
                "timeout_seconds": 900,
                "output_limit_bytes": 1_048_576,
                "command_policy_fingerprint": policy.fingerprint,
            },
        )

    def test_profile_rejects_mutable_images_and_non_default_deny_networking(self) -> None:
        cases: dict[str, object] = {
            "tag_only_image": "registry.internal.example/ai-merge/verify:latest",
            "tag_and_digest": IMAGE.replace("/verify@", "/verify:latest@"),
            "upper_case_digest": IMAGE[:-1] + "A",
            "short_digest": IMAGE[:-1],
            "network_none": "none",
            "network_host": "host",
        }
        policy = RunnerCommandPolicy.from_dict(valid_command_policy())

        for name, value in cases.items():
            with self.subTest(name=name):
                profile = valid_profile()
                profile["image" if "image" in name or "digest" in name else "network_mode"] = value

                with self.assertRaises(RunnerProfileError):
                    RunnerProfile.from_dict(profile, command_policy=policy)

    def test_profile_rejects_privilege_writable_root_capability_or_injection(self) -> None:
        cases: dict[str, object] = {
            "privileged": True,
            "read_only_root_filesystem": False,
            "capabilities_drop": [],
            "environment": {"PATH": "/unsafe"},
            "secret_refs": ["secret-ref://ai-merge/token"],
            "env_unknown_field": {"GITHUB_TOKEN": "not-a-real-token"},
            "token_unknown_field": "not-a-real-token",
            "host_mount_unknown_field": "/",
        }
        policy = RunnerCommandPolicy.from_dict(valid_command_policy())

        for name, value in cases.items():
            with self.subTest(name=name):
                profile = valid_profile()
                if name.endswith("unknown_field"):
                    profile[name.removesuffix("_unknown_field")] = value
                else:
                    profile[name] = value

                with self.assertRaises(RunnerProfileError):
                    RunnerProfile.from_dict(profile, command_policy=policy)

    def test_profile_rejects_unfrozen_raw_argv_and_unknown_command_id(self) -> None:
        policy = RunnerCommandPolicy.from_dict(valid_command_policy())
        profile = valid_profile()
        profile["argv"] = ["powershell", "-Command", "whoami"]
        with self.assertRaises(RunnerProfileError):
            RunnerProfile.from_dict(profile, command_policy=policy)

        profile = valid_profile()
        profile["command_id"] = "not-approved"
        with self.assertRaises(RunnerProfileError):
            RunnerProfile.from_dict(profile, command_policy=policy)

    def test_command_policy_rejects_shell_shapes_empty_argv_and_token_fields(self) -> None:
        cases: dict[str, object] = {
            "unknown_token": "not-a-real-token",
            "empty_argv": [],
            "shell": ["sh", "-c", "echo unsafe"],
            "powershell": ["powershell", "-Command", "echo unsafe"],
            "blank_argument": ["make", ""],
        }
        for name, value in cases.items():
            with self.subTest(name=name):
                policy = valid_command_policy()
                if name == "unknown_token":
                    policy["token"] = value
                else:
                    commands = deepcopy(policy["commands"])
                    assert isinstance(commands, dict)
                    commands["verify-static"] = value
                    policy["commands"] = commands

                with self.assertRaises(RunnerProfileError):
                    RunnerCommandPolicy.from_dict(policy)

    def test_resource_timeout_and_output_budgets_are_positive_and_bounded(self) -> None:
        policy = RunnerCommandPolicy.from_dict(valid_command_policy())
        cases: dict[str, object] = {
            "cpu_millis": 0,
            "memory_bytes": 0,
            "pids_limit": 0,
            "timeout_seconds": 3_601,
            "output_limit_bytes": 16 * 1_024 * 1_024 + 1,
        }
        for name, value in cases.items():
            with self.subTest(name=name):
                profile = valid_profile()
                if name in {"cpu_millis", "memory_bytes", "pids_limit"}:
                    resources = deepcopy(profile["resources"])
                    assert isinstance(resources, dict)
                    resources[name] = value
                    profile["resources"] = resources
                else:
                    profile[name] = value

                with self.assertRaises(RunnerProfileError):
                    RunnerProfile.from_dict(profile, command_policy=policy)

    def test_inputs_must_be_exact_plain_data_without_policy_object_confusion(self) -> None:
        policy = RunnerCommandPolicy.from_dict(valid_command_policy())
        with self.assertRaises(RunnerProfileError):
            RunnerProfile.from_dict(valid_profile(), command_policy=object())
        bypassed_policy = RunnerCommandPolicy(
            schema_version="v1",
            policy_id="bypassed-policy",
            commands={"verify-static": ("sh", "-c", "echo unsafe")},
        )
        with self.assertRaises(RunnerProfileError):
            RunnerProfile.from_dict(valid_profile(), command_policy=bypassed_policy)
        with self.assertRaises(RunnerProfileError):
            RunnerCommandPolicy.from_dict({"schema_version": "v1"})


if __name__ == "__main__":
    unittest.main()
