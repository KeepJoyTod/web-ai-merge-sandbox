"""Cross-platform, fail-fast verification entry for the AI Merge project."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import signal
import shutil
import subprocess
import sys
from typing import Callable, Sequence


PROJECT_ROOT = Path(__file__).resolve().parents[1]
_TERMINATION_WAIT_SECONDS = 5


@dataclass(frozen=True)
class TargetSpec:
    name: str
    unittest_arguments: tuple[str, ...]
    timeout_seconds: int
    command_kind: str = "unittest"


TARGETS = {
    "secret-scan": TargetSpec(
        name="secret-scan",
        unittest_arguments=(),
        timeout_seconds=120,
        command_kind="gitleaks",
    ),
    "test-unit": TargetSpec(
        name="test-unit",
        unittest_arguments=("discover", "-s", "tests/unit", "-p", "test_*.py", "-v"),
        timeout_seconds=120,
    ),
    "test-bundle": TargetSpec(
        name="test-bundle",
        unittest_arguments=(
            "tests.test_ai_merge_bundle",
            "tests.test_security_boundaries",
            "-v",
        ),
        timeout_seconds=600,
    ),
    "test-integration": TargetSpec(
        name="test-integration",
        unittest_arguments=(
            "discover",
            "-s",
            "tests/integration",
            "-p",
            "test_*.py",
            "-v",
        ),
        timeout_seconds=600,
    ),
}
_VERIFY_ORDER = ("secret-scan", "test-unit", "test-bundle", "test-integration")
_SECRET_SCAN_ENVIRONMENT_ALLOWLIST = frozenset(
    {
        "COMSPEC",
        "LANG",
        "LC_ALL",
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "TEMP",
        "TMP",
        "TZ",
        "WINDIR",
    }
)


def resolve_plan(target: str) -> tuple[TargetSpec, ...]:
    """Expand one allowlisted target into a fixed, fail-fast execution plan."""

    if target == "verify":
        return tuple(TARGETS[name] for name in _VERIFY_ORDER)
    if target not in TARGETS:
        raise ValueError("unknown verification target")
    return (TARGETS[target],)


def run_target(
    spec: TargetSpec,
    *,
    process_factory: Callable[..., object] = subprocess.Popen,
    python_executable: str = sys.executable,
    executable_resolver: Callable[[str], str | None] = shutil.which,
) -> int:
    """Run one suite with a bounded lifetime and process-tree cleanup."""

    if spec.command_kind == "gitleaks":
        gitleaks_executable = executable_resolver("gitleaks")
        if gitleaks_executable is None:
            print("[ai-merge] gitleaks is required for secret-scan", file=sys.stderr)
            return 127
        command = [
            gitleaks_executable,
            "git",
            "--no-banner",
            "--no-color",
            "--redact=100",
            f"--timeout={spec.timeout_seconds}",
            "--log-level=warn",
            "--exit-code=1",
            ".",
        ]
        environment = {
            key: value
            for key, value in os.environ.items()
            if key.upper() in _SECRET_SCAN_ENVIRONMENT_ALLOWLIST
        }
        environment["GIT_TERMINAL_PROMPT"] = "0"
    else:
        command = [python_executable, "-m", "unittest", *spec.unittest_arguments]
        environment = os.environ.copy()
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["PYTHONUTF8"] = "1"
        environment["GIT_TERMINAL_PROMPT"] = "0"
    options: dict[str, object] = {
        "cwd": str(PROJECT_ROOT),
        "env": environment,
        "stdin": subprocess.DEVNULL,
        "shell": False,
    }
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True

    print(
        f"[ai-merge] running {spec.name} (timeout={spec.timeout_seconds}s)",
        flush=True,
    )
    try:
        process = process_factory(command, **options)
    except OSError as error:
        print(f"[ai-merge] cannot start {spec.name}: {error}", file=sys.stderr)
        return 126

    try:
        return int(process.wait(timeout=spec.timeout_seconds))
    except subprocess.TimeoutExpired:
        print(f"[ai-merge] {spec.name} timed out", file=sys.stderr, flush=True)
        _terminate_process_tree(process)
        return 124
    except KeyboardInterrupt:
        print(f"[ai-merge] {spec.name} interrupted", file=sys.stderr, flush=True)
        _terminate_process_tree(process)
        return 130


def _terminate_process_tree(process: object) -> None:
    """Best-effort termination of the exact child tree owned by this runner."""

    pid = int(process.pid)
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                check=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,
                timeout=_TERMINATION_WAIT_SECONDS,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(pid, signal.SIGTERM)
        except (OSError, ProcessLookupError):
            pass

    try:
        process.wait(timeout=_TERMINATION_WAIT_SECONDS)
        return
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        if os.name != "nt":
            os.killpg(pid, signal.SIGKILL)
        process.kill()
    except (OSError, ProcessLookupError):
        pass
    try:
        process.wait(timeout=_TERMINATION_WAIT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        pass


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=(*TARGETS, "verify"))
    arguments = parser.parse_args(argv)
    for spec in resolve_plan(arguments.target):
        status = run_target(spec)
        if status != 0:
            return status
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
