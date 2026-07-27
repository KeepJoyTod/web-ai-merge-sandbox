"""Fail-closed policy loading and runtime mode decisions.

This package deliberately has no GitHub, filesystem, network, or environment
dependencies. Callers provide the policy text and runtime stop signal.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from fnmatch import fnmatchcase
from typing import Any, Mapping, Sequence
import tomllib


class PolicyError(ValueError):
    """Raised when policy input cannot safely be used."""


class RunMode(str, Enum):
    DISABLED = "disabled"
    SHADOW = "shadow"
    ADVISORY = "advisory"
    R0_CANARY = "r0_canary"


class StopSignal(str, Enum):
    NONE = "none"
    HARD_STOP = "hard_stop"
    QUALITY_STOP = "quality_stop"


@dataclass(frozen=True)
class R0Paths:
    allowlist: tuple[str, ...]
    denylist: tuple[str, ...]


@dataclass(frozen=True)
class Policy:
    schema_version: int
    policy_revision: str
    mode: RunMode
    r0: R0Paths


@dataclass(frozen=True)
class ModeDecision:
    mode: RunMode
    reason_code: str


_SCHEMA_VERSION = 1
_TOP_LEVEL_FIELDS = frozenset({"schema_version", "policy_revision", "mode", "r0"})
_R0_FIELDS = frozenset({"allowlist", "denylist"})


def load_policy(policy_toml: str | bytes) -> Policy:
    """Load exactly the supported policy schema or raise ``PolicyError``.

    A strict schema prevents a typo or a future privileged feature from being
    silently ignored by a production gate.
    """

    if not isinstance(policy_toml, (str, bytes)):
        raise PolicyError("policy TOML must be text or bytes")
    try:
        raw = tomllib.loads(policy_toml.decode("utf-8") if isinstance(policy_toml, bytes) else policy_toml)
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise PolicyError(f"invalid TOML: {exc}") from exc

    _require_exact_fields(raw, _TOP_LEVEL_FIELDS, "policy")
    schema_version = _require_int(raw, "schema_version", "policy")
    if schema_version != _SCHEMA_VERSION:
        raise PolicyError(f"unsupported schema_version: {schema_version}")

    policy_revision = _require_nonempty_string(raw, "policy_revision", "policy")
    mode_value = _require_nonempty_string(raw, "mode", "policy")
    try:
        mode = RunMode(mode_value)
    except ValueError as exc:
        raise PolicyError(f"unsupported mode: {mode_value}") from exc

    r0_raw = raw["r0"]
    if not isinstance(r0_raw, Mapping):
        raise PolicyError("policy.r0 must be a table")
    _require_exact_fields(r0_raw, _R0_FIELDS, "policy.r0")
    r0 = R0Paths(
        allowlist=_require_patterns(r0_raw, "allowlist", "policy.r0"),
        denylist=_require_patterns(r0_raw, "denylist", "policy.r0"),
    )
    return Policy(
        schema_version=schema_version,
        policy_revision=policy_revision,
        mode=mode,
        r0=r0,
    )


def decide_mode(policy: Policy, stop: StopSignal | str) -> ModeDecision:
    """Apply a runtime stop without granting an unsafe fallback.

    A hard stop always disables new AI merge actions. A quality stop preserves
    useful analysis but removes automatic acceptance. An unknown signal is
    treated as a hard failure rather than being ignored.
    """

    if not isinstance(policy, Policy):
        return ModeDecision(mode=RunMode.DISABLED, reason_code="invalid_policy")
    if stop == StopSignal.NONE:
        return ModeDecision(mode=policy.mode, reason_code="configured_mode")
    if stop == StopSignal.HARD_STOP:
        return ModeDecision(mode=RunMode.DISABLED, reason_code="hard_stop")
    if stop == StopSignal.QUALITY_STOP:
        return ModeDecision(mode=RunMode.ADVISORY, reason_code="quality_stop")
    return ModeDecision(mode=RunMode.DISABLED, reason_code="unknown_stop")


def is_r0_eligible(policy: Policy, paths: Sequence[str]) -> bool:
    """Return whether every changed repository-relative path is R0 eligible."""

    if not isinstance(policy, Policy) or not paths:
        return False
    for path in paths:
        if not _is_safe_repo_path(path):
            return False
        if any(fnmatchcase(path, pattern) for pattern in policy.r0.denylist):
            return False
        if not any(fnmatchcase(path, pattern) for pattern in policy.r0.allowlist):
            return False
    return True


def _require_exact_fields(value: Mapping[str, Any], allowed: frozenset[str], label: str) -> None:
    unknown = set(value) - allowed
    missing = allowed - set(value)
    if unknown:
        raise PolicyError(f"{label} contains unknown fields: {', '.join(sorted(unknown))}")
    if missing:
        raise PolicyError(f"{label} is missing required fields: {', '.join(sorted(missing))}")


def _require_int(value: Mapping[str, Any], field: str, label: str) -> int:
    result = value[field]
    if type(result) is not int:
        raise PolicyError(f"{label}.{field} must be an integer")
    return result


def _require_nonempty_string(value: Mapping[str, Any], field: str, label: str) -> str:
    result = value[field]
    if not isinstance(result, str) or not result.strip():
        raise PolicyError(f"{label}.{field} must be a non-empty string")
    return result


def _require_patterns(value: Mapping[str, Any], field: str, label: str) -> tuple[str, ...]:
    result = value[field]
    if not isinstance(result, list) or not result:
        raise PolicyError(f"{label}.{field} must be a non-empty list")
    patterns: list[str] = []
    for pattern in result:
        if not isinstance(pattern, str) or not pattern or not _is_safe_repo_path(pattern, allow_glob=True):
            raise PolicyError(f"{label}.{field} contains an unsafe path pattern")
        patterns.append(pattern)
    return tuple(patterns)


def _is_safe_repo_path(path: object, *, allow_glob: bool = False) -> bool:
    if not isinstance(path, str) or not path or "\x00" in path or "\\" in path:
        return False
    if path.startswith("/") or path.startswith("./") or path.startswith("~"):
        return False
    parts = path.split("/")
    if any(not part or part == ".." for part in parts):
        return False
    if ":" in parts[0]:
        return False
    if not allow_glob and any(character in path for character in "*?[]"):
        return False
    return True


__all__ = [
    "ModeDecision",
    "Policy",
    "PolicyError",
    "R0Paths",
    "RunMode",
    "StopSignal",
    "decide_mode",
    "is_r0_eligible",
    "load_policy",
]
