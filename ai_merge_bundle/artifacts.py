from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import uuid
from typing import Any, Iterable

from .errors import BundleError


class BundleWorkspace:
    def __init__(self, output: Path, protected_roots: Iterable[Path]) -> None:
        self.output = output.resolve(strict=False)
        self.protected_roots = tuple(root.resolve(strict=False) for root in protected_roots)
        self.owner_id = str(uuid.uuid4())
        self.owner_marker = self.output / ".ai-merge-bundle-owner"
        self.incomplete_marker = self.output / "INCOMPLETE"
        self._committed = False

    def __enter__(self) -> BundleWorkspace:
        if self.output.exists():
            raise BundleError(f"Output path already exists: {self.output}")
        parent = self.output.parent
        if not parent.is_dir():
            raise BundleError("Output parent directory must already exist")
        _reject_indirect_parent(parent)
        for root in self.protected_roots:
            if _is_within(self.output, root):
                raise BundleError("Output path must be outside the source worktree and Git directory")
        try:
            self.output.mkdir(mode=0o700, exist_ok=False)
        except OSError as exc:
            raise BundleError(f"Cannot create output directory exclusively: {exc}") from exc
        try:
            self.owner_marker.write_text(self.owner_id, encoding="ascii", newline="")
            self.incomplete_marker.write_text(
                "Bundle construction did not complete. Do not use this directory.\n",
                encoding="utf-8",
                newline="\n",
            )
        except OSError as exc:
            self._cleanup_initialization()
            raise BundleError(f"Cannot create output directory exclusively: {exc}") from exc
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        if not self._committed:
            self._cleanup_owned_output()

    def commit(self) -> None:
        try:
            self.incomplete_marker.unlink()
            self.owner_marker.unlink()
        except OSError as exc:
            raise BundleError(f"Cannot finalize output directory: {exc}") from exc
        self._committed = True

    def ensure_directory(self, relative_path: str) -> Path:
        target = self._target(relative_path)
        target.mkdir(parents=True, exist_ok=True)
        return target

    def write_bytes(self, relative_path: str, content: bytes) -> Path:
        target = self._target(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open("xb") as stream:
                stream.write(content)
        except OSError as exc:
            raise BundleError(f"Cannot write artifact '{relative_path}': {exc}") from exc
        return target

    def write_text(self, relative_path: str, content: str) -> Path:
        return self.write_bytes(relative_path, content.encode("utf-8"))

    def write_json(self, relative_path: str, value: Any) -> Path:
        serialized = json.dumps(
            value,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        return self.write_text(relative_path, serialized + "\n")

    def write_jsonl(self, relative_path: str, records: Iterable[dict[str, Any]]) -> Path:
        lines = [
            json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            for record in records
        ]
        return self.write_text(relative_path, "\n".join(lines) + ("\n" if lines else ""))

    def integrity(self, *, exclude: tuple[str, ...] = ()) -> dict[str, dict[str, object]]:
        excluded = set(exclude) | {
            self.owner_marker.name,
            self.incomplete_marker.name,
        }
        result: dict[str, dict[str, object]] = {}
        for path in sorted(item for item in self.output.rglob("*") if item.is_file()):
            relative = path.relative_to(self.output).as_posix()
            if relative in excluded:
                continue
            digest = hashlib.sha256()
            size = 0
            with path.open("rb") as stream:
                while chunk := stream.read(128 * 1024):
                    digest.update(chunk)
                    size += len(chunk)
            result[relative] = {"sha256": digest.hexdigest(), "size_bytes": size}
        return result

    def _target(self, relative_path: str) -> Path:
        pure = PurePosixPath(relative_path)
        if pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
            raise BundleError(f"Invalid artifact path: {relative_path}")
        target = self.output.joinpath(*pure.parts).resolve(strict=False)
        if not _is_within(target, self.output):
            raise BundleError(f"Artifact path escapes output: {relative_path}")
        return target

    def _cleanup_owned_output(self) -> None:
        try:
            if not self.output.is_dir() or not self.owner_marker.is_file():
                return
            if self.owner_marker.read_text(encoding="ascii") != self.owner_id:
                return
            shutil.rmtree(self.output)
        except OSError:
            # A retained INCOMPLETE marker is safer than deleting an uncertain target.
            return

    def _cleanup_initialization(self) -> None:
        # The output directory was created exclusively and no artifacts exist yet.
        for marker in (self.incomplete_marker, self.owner_marker):
            try:
                marker.unlink(missing_ok=True)
            except OSError:
                return
        try:
            self.output.rmdir()
        except OSError:
            return


def _is_within(path: Path, root: Path) -> bool:
    path_text = os.path.normcase(os.fspath(path.resolve(strict=False)))
    root_text = os.path.normcase(os.fspath(root.resolve(strict=False)))
    try:
        return os.path.commonpath((path_text, root_text)) == root_text
    except ValueError:
        return False


def _reject_indirect_parent(parent: Path) -> None:
    current = parent
    while True:
        if current.is_symlink() or (
            hasattr(current, "is_junction") and current.is_junction()
        ):
            raise BundleError("Output parent must not traverse a symlink or junction")
        if current.parent == current:
            break
        current = current.parent
