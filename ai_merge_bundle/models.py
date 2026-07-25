from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Revision:
    requested: str
    commit: str
    tree: str


@dataclass(frozen=True)
class DiffEntry:
    status: str
    old_mode: str
    new_mode: str
    old_oid: str | None
    new_oid: str | None
    old_path: str | None
    new_path: str | None

    @property
    def paths(self) -> tuple[str, ...]:
        return tuple(
            dict.fromkeys(
                path for path in (self.old_path, self.new_path) if path is not None
            )
        )


@dataclass(frozen=True)
class TreeEntry:
    mode: str
    object_type: str
    oid: str
    path: str


@dataclass(frozen=True)
class ObjectInfo:
    oid: str
    object_type: str
    size: int


@dataclass(frozen=True)
class PreflightResult:
    status: str
    exit_code: int | None
    result_tree_oid: str | None
    output: bytes
    execution_mode: str
    error: str | None = None
    result_patch: bytes | None = None
