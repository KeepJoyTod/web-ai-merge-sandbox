"""Pure, default-deny runner profile contracts.

This module is deliberately only a schema and manifest projection boundary. It
does not read files or environment variables, open network connections, or
start a process. A deployment adapter must enforce the resulting profile in an
isolated runner; unknown or unsafe configuration is rejected here first.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re
from types import MappingProxyType

from ai_merge_platform.contracts import canonical_json_bytes, sha256_hex


_SCHEMA_VERSION = "v1"
_NETWORK_MODE = "default-deny"
_CAPABILITY_DROP = ("ALL",)
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
_SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_IMAGE_SEGMENT_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_REGISTRY_SEGMENT_RE = re.compile(r"^[a-z0-9][a-z0-9.-]*(?::[0-9]{1,5})?$")
_SHELL_EXECUTABLES = frozenset(
    {"bash", "cmd", "cmd.exe", "dash", "fish", "pwsh", "powershell", "sh", "zsh"}
)
_MAX_COMMANDS = 64
_MAX_ARGV_ITEMS = 64
_MAX_ARGV_BYTES = 16_384
_MIN_CPU_MILLIS = 100
_MAX_CPU_MILLIS = 16_000
_MIN_MEMORY_BYTES = 64 * 1_024 * 1_024
_MAX_MEMORY_BYTES = 64 * 1_024 * 1_024 * 1_024
_MIN_PIDS_LIMIT = 16
_MAX_PIDS_LIMIT = 4_096
_MAX_TIMEOUT_SECONDS = 3_600
_MIN_OUTPUT_LIMIT_BYTES = 1_024
_MAX_OUTPUT_LIMIT_BYTES = 16 * 1_024 * 1_024


class RunnerProfileError(ValueError):
    """Raised when a runner profile cannot safely be projected."""


@dataclass(frozen=True)
class RunnerResources:
    """Bounded compute limits a runner adapter must apply exactly."""

    cpu_millis: int
    memory_bytes: int
    pids_limit: int


@dataclass(frozen=True)
class RunnerCommandPolicy:
    """Trusted immutable argv mapping referenced by runner profiles.

    A profile supplies a command identifier only. It never accepts a raw argv,
    so untrusted candidate data cannot replace the policy-frozen command.
    """

    schema_version: str
    policy_id: str
    commands: Mapping[str, tuple[str, ...]]

    @classmethod
    def from_dict(cls, payload: object) -> "RunnerCommandPolicy":
        data = _mapping(payload, "runner command policy")
        _require_exact_keys(
            data, {"schema_version", "policy_id", "commands"}, "runner command policy"
        )
        commands = _commands(data["commands"])
        return cls(
            schema_version=_schema_version(data["schema_version"]),
            policy_id=_identifier(data["policy_id"], "policy_id"),
            commands=MappingProxyType(commands),
        )

    def as_dict(self) -> dict[str, object]:
        """Return a canonical, serializable policy representation."""

        _validate_command_policy(self)
        return {
            "schema_version": self.schema_version,
            "policy_id": self.policy_id,
            "commands": {name: list(argv) for name, argv in self.commands.items()},
        }

    @property
    def fingerprint(self) -> str:
        """Return the stable digest bound into every projected profile."""

        return sha256_hex(canonical_json_bytes(self.as_dict()))

    def command_argv(self, command_id: object) -> tuple[str, ...]:
        """Resolve exactly one frozen argv or reject a missing command id."""

        _validate_command_policy(self)
        identifier = _identifier(command_id, "command_id")
        try:
            return self.commands[identifier]
        except KeyError as error:
            raise RunnerProfileError("command_id is not approved by command policy") from error


@dataclass(frozen=True)
class RunnerProfile:
    """An immutable default-deny runner configuration, not an executor."""

    schema_version: str
    profile_id: str
    image: str
    network_mode: str
    privileged: bool
    read_only_root_filesystem: bool
    capabilities_drop: tuple[str, ...]
    command_id: str
    command_argv: tuple[str, ...]
    resources: RunnerResources
    timeout_seconds: int
    output_limit_bytes: int
    command_policy_fingerprint: str

    @classmethod
    def from_dict(
        cls, payload: object, *, command_policy: object
    ) -> "RunnerProfile":
        """Validate exact configuration and bind it to policy-owned argv."""

        data = _mapping(payload, "runner profile")
        _require_exact_keys(
            data,
            {
                "schema_version",
                "profile_id",
                "image",
                "network_mode",
                "privileged",
                "read_only_root_filesystem",
                "capabilities_drop",
                "environment",
                "secret_refs",
                "command_id",
                "resources",
                "timeout_seconds",
                "output_limit_bytes",
            },
            "runner profile",
        )
        if not isinstance(command_policy, RunnerCommandPolicy):
            raise RunnerProfileError("command_policy must be a RunnerCommandPolicy")
        _validate_command_policy(command_policy)
        if data["network_mode"] != _NETWORK_MODE:
            raise RunnerProfileError("network_mode must be default-deny")
        if data["privileged"] is not False:
            raise RunnerProfileError("privileged must be false")
        if data["read_only_root_filesystem"] is not True:
            raise RunnerProfileError("read_only_root_filesystem must be true")
        if _string_tuple(data["capabilities_drop"], "capabilities_drop") != _CAPABILITY_DROP:
            raise RunnerProfileError("capabilities_drop must be exactly [ALL]")
        _empty_mapping(data["environment"], "environment")
        _empty_list(data["secret_refs"], "secret_refs")
        command_id = _identifier(data["command_id"], "command_id")
        return cls(
            schema_version=_schema_version(data["schema_version"]),
            profile_id=_identifier(data["profile_id"], "profile_id"),
            image=_immutable_image(data["image"]),
            network_mode=_NETWORK_MODE,
            privileged=False,
            read_only_root_filesystem=True,
            capabilities_drop=_CAPABILITY_DROP,
            command_id=command_id,
            command_argv=command_policy.command_argv(command_id),
            resources=_resources(data["resources"]),
            timeout_seconds=_bounded_int(
                data["timeout_seconds"], "timeout_seconds", 1, _MAX_TIMEOUT_SECONDS
            ),
            output_limit_bytes=_bounded_int(
                data["output_limit_bytes"],
                "output_limit_bytes",
                _MIN_OUTPUT_LIMIT_BYTES,
                _MAX_OUTPUT_LIMIT_BYTES,
            ),
            command_policy_fingerprint=command_policy.fingerprint,
        )

    def as_manifest(self) -> dict[str, object]:
        """Project structured data for a runner adapter; this never executes it."""

        _validate_profile_instance(self)
        return {
            "schema_version": self.schema_version,
            "profile_id": self.profile_id,
            "image": self.image,
            "network_mode": self.network_mode,
            "privileged": self.privileged,
            "read_only_root_filesystem": self.read_only_root_filesystem,
            "capabilities_drop": list(self.capabilities_drop),
            "environment": {},
            "secret_refs": [],
            "command_id": self.command_id,
            "command_argv": list(self.command_argv),
            "resources": {
                "cpu_millis": self.resources.cpu_millis,
                "memory_bytes": self.resources.memory_bytes,
                "pids_limit": self.resources.pids_limit,
            },
            "timeout_seconds": self.timeout_seconds,
            "output_limit_bytes": self.output_limit_bytes,
            "command_policy_fingerprint": self.command_policy_fingerprint,
        }

    @property
    def fingerprint(self) -> str:
        """Return the stable digest of the non-executing manifest projection."""

        return sha256_hex(canonical_json_bytes(self.as_manifest()))


def _mapping(value: object, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise RunnerProfileError(f"{label} must be a string-keyed object")
    return value


def _require_exact_keys(data: Mapping[str, object], expected: set[str], label: str) -> None:
    actual = set(data)
    if actual != expected:
        raise RunnerProfileError(
            f"{label} fields mismatch: missing={sorted(expected - actual)}, "
            f"unexpected={sorted(actual - expected)}"
        )


def _schema_version(value: object) -> str:
    if value != _SCHEMA_VERSION:
        raise RunnerProfileError("unsupported schema_version")
    return value


def _identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise RunnerProfileError(f"{label} must be a lowercase bounded identifier")
    return value


def _commands(value: object) -> dict[str, tuple[str, ...]]:
    data = _mapping(value, "commands")
    if not data or len(data) > _MAX_COMMANDS:
        raise RunnerProfileError("commands must be a non-empty bounded object")
    commands: dict[str, tuple[str, ...]] = {}
    for command_id, argv in data.items():
        if not isinstance(argv, list):
            raise RunnerProfileError(f"command {command_id} must have an argv list")
        commands[_identifier(command_id, "command id")] = _argv(argv, command_id)
    return commands


def _argv(value: object, label: str) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)) or not value or len(value) > _MAX_ARGV_ITEMS:
        raise RunnerProfileError(f"command {label} must have a bounded non-empty argv sequence")
    if any(not isinstance(argument, str) or not argument or "\x00" in argument for argument in value):
        raise RunnerProfileError(f"command {label} has an unsafe argv argument")
    if sum(len(argument.encode("utf-8")) for argument in value) > _MAX_ARGV_BYTES:
        raise RunnerProfileError(f"command {label} exceeds the argv byte budget")
    executable = value[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
    if executable in _SHELL_EXECUTABLES:
        raise RunnerProfileError(f"command {label} must not invoke a shell")
    return tuple(value)


def _validate_command_policy(value: object) -> None:
    if not isinstance(value, RunnerCommandPolicy):
        raise RunnerProfileError("command_policy must be a RunnerCommandPolicy")
    _schema_version(value.schema_version)
    _identifier(value.policy_id, "policy_id")
    commands = _mapping(value.commands, "commands")
    if not commands or len(commands) > _MAX_COMMANDS:
        raise RunnerProfileError("commands must be a non-empty bounded object")
    for command_id, argv in commands.items():
        _identifier(command_id, "command id")
        if not isinstance(argv, tuple):
            raise RunnerProfileError("command policy argv must be an immutable tuple")
        _argv(argv, command_id)


def _immutable_image(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 512 or value.count("@") != 1:
        raise RunnerProfileError("image must be an immutable sha256 digest reference")
    repository, digest = value.split("@", 1)
    if not _SHA256_RE.fullmatch(digest) or not _image_repository(repository):
        raise RunnerProfileError("image must be an immutable sha256 digest reference")
    return value


def _image_repository(value: str) -> bool:
    parts = value.split("/")
    if not parts or any(not part for part in parts):
        return False
    if not _IMAGE_SEGMENT_RE.fullmatch(parts[-1]):
        return False
    for part in parts[:-1]:
        if not _REGISTRY_SEGMENT_RE.fullmatch(part):
            return False
        if ":" in part and int(part.rsplit(":", 1)[1]) > 65_535:
            return False
    return True


def _empty_mapping(value: object, label: str) -> None:
    if not isinstance(value, Mapping) or value:
        raise RunnerProfileError(f"{label} must be an empty object")


def _empty_list(value: object, label: str) -> None:
    if not isinstance(value, list) or value:
        raise RunnerProfileError(f"{label} must be an empty list")


def _string_tuple(value: object, label: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise RunnerProfileError(f"{label} must be a string list")
    return tuple(value)


def _resources(value: object) -> RunnerResources:
    data = _mapping(value, "resources")
    _require_exact_keys(data, {"cpu_millis", "memory_bytes", "pids_limit"}, "resources")
    return RunnerResources(
        cpu_millis=_bounded_int(
            data["cpu_millis"], "resources.cpu_millis", _MIN_CPU_MILLIS, _MAX_CPU_MILLIS
        ),
        memory_bytes=_bounded_int(
            data["memory_bytes"],
            "resources.memory_bytes",
            _MIN_MEMORY_BYTES,
            _MAX_MEMORY_BYTES,
        ),
        pids_limit=_bounded_int(
            data["pids_limit"], "resources.pids_limit", _MIN_PIDS_LIMIT, _MAX_PIDS_LIMIT
        ),
    )


def _bounded_int(value: object, label: str, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise RunnerProfileError(f"{label} must be an integer in [{minimum}, {maximum}]")
    return value


def _validate_profile_instance(profile: "RunnerProfile") -> None:
    _schema_version(profile.schema_version)
    _identifier(profile.profile_id, "profile_id")
    _immutable_image(profile.image)
    if profile.network_mode != _NETWORK_MODE or profile.privileged is not False:
        raise RunnerProfileError("profile lost default-deny privilege boundary")
    if profile.read_only_root_filesystem is not True or profile.capabilities_drop != _CAPABILITY_DROP:
        raise RunnerProfileError("profile lost filesystem or capability boundary")
    _identifier(profile.command_id, "command_id")
    if not isinstance(profile.command_argv, tuple):
        raise RunnerProfileError("command_argv must be an immutable tuple")
    _argv(profile.command_argv, profile.command_id)
    if not isinstance(profile.resources, RunnerResources):
        raise RunnerProfileError("resources must be RunnerResources")
    _resources(
        {
            "cpu_millis": profile.resources.cpu_millis,
            "memory_bytes": profile.resources.memory_bytes,
            "pids_limit": profile.resources.pids_limit,
        }
    )
    _bounded_int(profile.timeout_seconds, "timeout_seconds", 1, _MAX_TIMEOUT_SECONDS)
    _bounded_int(
        profile.output_limit_bytes,
        "output_limit_bytes",
        _MIN_OUTPUT_LIMIT_BYTES,
        _MAX_OUTPUT_LIMIT_BYTES,
    )
    if not isinstance(profile.command_policy_fingerprint, str) or not re.fullmatch(
        r"[0-9a-f]{64}", profile.command_policy_fingerprint
    ):
        raise RunnerProfileError("command_policy_fingerprint must be a sha256 digest")


__all__ = [
    "RunnerCommandPolicy",
    "RunnerProfile",
    "RunnerProfileError",
    "RunnerResources",
]
