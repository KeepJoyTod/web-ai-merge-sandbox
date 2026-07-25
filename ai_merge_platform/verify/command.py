"""Fail-closed execution of policy-frozen verification commands.

This boundary intentionally accepts only argv, cwd, timeout, and an output
budget.  It has no shell command string or caller-provided environment seam.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import os
import subprocess
import threading
import time
from typing import BinaryIO


@dataclass(frozen=True)
class CheckSpec:
    """A policy-frozen command specification for one deterministic check."""

    argv: tuple[str, ...]
    cwd: str
    timeout_seconds: float
    output_limit_bytes: int


@dataclass(frozen=True)
class CheckResult:
    """An explicit result that never treats an unknown process state as success."""

    status: str
    reason_code: str | None
    exit_code: int | None
    output_bytes: int


@dataclass
class _OutputState:
    limit: int
    output_bytes: int = 0
    exceeded: bool = False
    reader_failed: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)


_ENVIRONMENT_ALLOWLIST = frozenset(
    {
        "COMSPEC",
        "LANG",
        "LC_ALL",
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "TZ",
        "WINDIR",
    }
)
_POLL_INTERVAL_SECONDS = 0.01
_REAP_TIMEOUT_SECONDS = 1.0


def run_check(spec: object) -> CheckResult:
    """Execute one frozen argv command and return a fail-closed result.

    ``shell`` is always false. The child receives a small allowlisted
    environment, so it cannot inherit credentials, proxy settings, SSH agents,
    or user-home configuration from the host.
    """

    if not _valid_spec(spec):
        return _failure("invalid_check_spec")
    assert isinstance(spec, CheckSpec)

    try:
        process = subprocess.Popen(
            spec.argv,
            cwd=spec.cwd,
            env=_child_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            close_fds=True,
        )
    except Exception:
        return _failure("execution_error")

    state = _OutputState(limit=spec.output_limit_bytes)
    readers = _start_readers(process, state)
    deadline = time.monotonic() + spec.timeout_seconds
    reason_code: str | None = None

    while process.poll() is None:
        if state.exceeded:
            reason_code = "output_limit_exceeded"
            _terminate_and_reap(process)
            break
        if time.monotonic() >= deadline:
            reason_code = "timeout"
            _terminate_and_reap(process)
            break
        time.sleep(_POLL_INTERVAL_SECONDS)

    if process.poll() is None:
        _terminate_and_reap(process)
        reason_code = reason_code or "execution_error"

    for reader in readers:
        reader.join(_REAP_TIMEOUT_SECONDS)

    if any(reader.is_alive() for reader in readers) or state.reader_failed:
        return _failure("execution_error", exit_code=process.returncode, state=state)
    if state.exceeded:
        return _failure("output_limit_exceeded", exit_code=process.returncode, state=state)
    if reason_code is not None:
        return _failure(reason_code, exit_code=process.returncode, state=state)
    if process.returncode != 0:
        return _failure("nonzero_exit", exit_code=process.returncode, state=state)
    return CheckResult(
        status="success",
        reason_code=None,
        exit_code=process.returncode,
        output_bytes=state.output_bytes,
    )


def _valid_spec(value: object) -> bool:
    if not isinstance(value, CheckSpec):
        return False
    if not isinstance(value.argv, tuple) or not value.argv:
        return False
    if any(not isinstance(argument, str) or not argument for argument in value.argv):
        return False
    if not isinstance(value.cwd, str) or not value.cwd:
        return False
    if (
        isinstance(value.timeout_seconds, bool)
        or not isinstance(value.timeout_seconds, (int, float))
        or not math.isfinite(value.timeout_seconds)
        or value.timeout_seconds <= 0
    ):
        return False
    return (
        type(value.output_limit_bytes) is int and value.output_limit_bytes > 0
    )


def _child_environment() -> dict[str, str]:
    """Return a minimal host-derived environment without credentials.

    Windows environment names are case-insensitive, hence the normalized
    comparison before retaining an allowlisted variable. Home and temporary
    directory variables are deliberately excluded: a production runner must
    provide them as empty, pod-local directories rather than inherit the host.
    """

    environment: dict[str, str] = {}
    for key, value in os.environ.items():
        normalized = key.upper()
        if normalized in _ENVIRONMENT_ALLOWLIST:
            environment[key] = value
    return environment


def _start_readers(
    process: subprocess.Popen[bytes], state: _OutputState
) -> tuple[threading.Thread, threading.Thread]:
    assert process.stdout is not None
    assert process.stderr is not None
    readers = (
        threading.Thread(target=_drain, args=(process.stdout, state), daemon=True),
        threading.Thread(target=_drain, args=(process.stderr, state), daemon=True),
    )
    for reader in readers:
        reader.start()
    return readers


def _drain(stream: BinaryIO, state: _OutputState) -> None:
    try:
        while chunk := stream.read(4_096):
            with state.lock:
                state.output_bytes += len(chunk)
                if state.output_bytes > state.limit:
                    state.exceeded = True
    except Exception:
        with state.lock:
            state.reader_failed = True
    finally:
        try:
            stream.close()
        except Exception:
            with state.lock:
                state.reader_failed = True


def _terminate_and_reap(process: subprocess.Popen[bytes]) -> None:
    try:
        process.terminate()
    except (OSError, ProcessLookupError):
        pass
    try:
        process.wait(timeout=_REAP_TIMEOUT_SECONDS)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        process.kill()
    except (OSError, ProcessLookupError):
        pass
    try:
        process.wait(timeout=_REAP_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _failure(
    reason_code: str,
    *,
    exit_code: int | None = None,
    state: _OutputState | None = None,
) -> CheckResult:
    return CheckResult(
        status="failure",
        reason_code=reason_code,
        exit_code=exit_code,
        output_bytes=0 if state is None else state.output_bytes,
    )


__all__ = ["CheckResult", "CheckSpec", "run_check"]
