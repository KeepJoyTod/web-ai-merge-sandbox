"""Fail-closed structural validation for model-supplied unified diffs.

This module deliberately does not invoke Git or apply a patch.  It only
validates the small, textual patch subset that a later isolated verifier may
choose to apply.  A caller must still apply the accepted patch in an isolated
checkout and compare the observed tree.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import re


class PatchPrecheckError(ValueError):
    """Raised when a patch is unsafe, outside scope, or structurally incomplete."""


@dataclass(frozen=True)
class PatchPrecheckResult:
    """The closed set of repository-relative paths mentioned by a safe patch."""

    touched_paths: tuple[str, ...]


_DIFF_HEADER = re.compile(r"^diff --git a/(.+) b/(.+)$")
_FILE_HEADER = re.compile(r"^(---|\+\+\+) (.+)$")
_HUNK_HEADER = re.compile(
    r"^@@ -(?P<old_start>0|[1-9][0-9]*)(?:,(?P<old_count>0|[1-9][0-9]*))? "
    r"\+(?P<new_start>0|[1-9][0-9]*)(?:,(?P<new_count>0|[1-9][0-9]*))? @@(?: .*)?$"
)
_INDEX = re.compile(r"^index [0-9a-f]+\.\.[0-9a-f]+(?: [0-7]{6})?$")
_SIMILARITY = re.compile(r"^(?:similarity|dissimilarity) index [0-9]{1,3}%$")
_MODE_LINE = re.compile(r"^(?:old mode|new mode|new file mode|deleted file mode) ")
_BINARY_LINE = re.compile(r"^(?:GIT binary patch|Binary files |literal [0-9]+$|delta [0-9]+$)")


def precheck_unified_diff_patch(
    patch: object, path_closure: Iterable[str] | object
) -> PatchPrecheckResult:
    """Validate a complete textual unified diff against an exact path closure.

    This public boundary is intentionally conservative.  It rejects binary,
    mode, and submodule representations; filename quoting; partial hunks; and
    every path outside the supplied repository-relative closure.  It returns
    only normalized paths, never filesystem paths or a patch application result.
    """

    allowed_paths = _normalize_closure(path_closure)
    if not isinstance(patch, str) or not patch or "\x00" in patch:
        raise PatchPrecheckError("patch must be a non-empty NUL-free string")
    if not patch.endswith("\n"):
        raise PatchPrecheckError("patch must end with a newline")

    lines = patch.splitlines()
    if not lines or lines[0].startswith("diff --git ") is False:
        raise PatchPrecheckError("patch must begin with a Git diff header")
    _reject_unsupported_content(lines)

    touched: set[str] = set()
    index = 0
    while index < len(lines):
        if not lines[index].startswith("diff --git "):
            raise PatchPrecheckError("unexpected content outside a diff section")
        next_index = _next_diff_header(lines, index + 1)
        touched.update(_validate_section(lines[index:next_index], allowed_paths))
        index = next_index

    return PatchPrecheckResult(touched_paths=tuple(sorted(touched)))


def _normalize_closure(value: Iterable[str] | object) -> frozenset[str]:
    if isinstance(value, (str, bytes)):
        raise PatchPrecheckError("path_closure must be an iterable of paths")
    try:
        paths = tuple(value)  # type: ignore[arg-type]
    except TypeError as error:
        raise PatchPrecheckError("path_closure must be an iterable of paths") from error
    if not paths:
        raise PatchPrecheckError("path_closure must not be empty")
    return frozenset(_normalize_path(path) for path in paths)


def _normalize_path(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise PatchPrecheckError("path must be a non-empty string")
    if "\x00" in value or "\\" in value or value.startswith(("/", "~")):
        raise PatchPrecheckError("path must be repository-relative POSIX text")
    if re.match(r"^[A-Za-z]:", value) or value.startswith("//"):
        raise PatchPrecheckError("path must not be absolute")
    if '"' in value or value.endswith("/"):
        raise PatchPrecheckError("quoted or directory paths are unsupported")
    components = value.split("/")
    if any(component in {"", ".", ".."} for component in components):
        raise PatchPrecheckError("path traversal is not allowed")
    return value


def _reject_unsupported_content(lines: list[str]) -> None:
    for line in lines:
        if _MODE_LINE.match(line) or _BINARY_LINE.match(line):
            raise PatchPrecheckError("binary or mode patch content is unsupported")
        if "Subproject commit " in line or "160000" in line:
            raise PatchPrecheckError("submodule patch content is unsupported")


def _next_diff_header(lines: list[str], start: int) -> int:
    for index in range(start, len(lines)):
        if lines[index].startswith("diff --git "):
            return index
    return len(lines)


def _validate_section(section: list[str], allowed_paths: frozenset[str]) -> set[str]:
    if not section:
        raise PatchPrecheckError("empty diff section")
    match = _DIFF_HEADER.fullmatch(section[0])
    if match is None:
        raise PatchPrecheckError("unsupported Git diff header")
    old_path = _normalize_path(match.group(1))
    new_path = _normalize_path(match.group(2))
    touched = {old_path, new_path}
    _require_in_closure(touched, allowed_paths)

    rename_from: str | None = None
    rename_to: str | None = None
    copy_from: str | None = None
    copy_to: str | None = None
    saw_file_headers = False
    saw_hunk = False
    pure_operation_similarity_is_exact = False
    similarity_line: str | None = None
    index = 1
    while index < len(section):
        line = section[index]
        if _INDEX.fullmatch(line):
            index += 1
            continue
        if _SIMILARITY.fullmatch(line):
            if similarity_line is not None:
                raise PatchPrecheckError("duplicate similarity metadata")
            similarity_line = line
            if line == "similarity index 100%":
                pure_operation_similarity_is_exact = True
            index += 1
            continue
        if line.startswith("rename from "):
            rename_from = _single_metadata_path(rename_from, line, "rename from ")
            index += 1
            continue
        if line.startswith("rename to "):
            rename_to = _single_metadata_path(rename_to, line, "rename to ")
            index += 1
            continue
        if line.startswith("copy from "):
            copy_from = _single_metadata_path(copy_from, line, "copy from ")
            index += 1
            continue
        if line.startswith("copy to "):
            copy_to = _single_metadata_path(copy_to, line, "copy to ")
            index += 1
            continue
        if line.startswith("--- "):
            if saw_file_headers or index + 1 >= len(section):
                raise PatchPrecheckError("incomplete file header pair")
            old_file = _parse_file_header(line, "---", old_path)
            new_file = _parse_file_header(section[index + 1], "+++", new_path)
            touched.update(path for path in (old_file, new_file) if path is not None)
            _require_in_closure(touched, allowed_paths)
            saw_file_headers = True
            index += 2
            continue
        if line.startswith("@@ "):
            if not saw_file_headers:
                raise PatchPrecheckError("hunk requires file headers")
            index = _validate_hunk(section, index)
            saw_hunk = True
            continue
        raise PatchPrecheckError("unsupported or incomplete diff section content")

    _validate_rename_or_copy(
        old_path,
        new_path,
        rename_from,
        rename_to,
        copy_from,
        copy_to,
        touched,
        allowed_paths,
    )
    if saw_file_headers != saw_hunk:
        raise PatchPrecheckError("file patch is missing a complete hunk")
    if not saw_file_headers and not (
        (rename_from is not None and rename_to is not None)
        or (copy_from is not None and copy_to is not None)
    ):
        raise PatchPrecheckError("diff section is missing file content")
    if not saw_file_headers and not pure_operation_similarity_is_exact:
        raise PatchPrecheckError("pure rename or copy must have exact similarity")
    return touched


def _single_metadata_path(previous: str | None, line: str, prefix: str) -> str:
    if previous is not None:
        raise PatchPrecheckError("duplicate rename or copy metadata")
    return _normalize_path(line[len(prefix) :])


def _parse_file_header(line: str, marker: str, expected_path: str) -> str | None:
    match = _FILE_HEADER.fullmatch(line)
    if match is None or match.group(1) != marker:
        raise PatchPrecheckError("invalid file header")
    value = match.group(2)
    if value == "/dev/null":
        return None
    prefix = "a/" if marker == "---" else "b/"
    if not value.startswith(prefix):
        raise PatchPrecheckError("file header path must have the expected prefix")
    path = _normalize_path(value[len(prefix) :])
    if path != expected_path:
        raise PatchPrecheckError("file header does not match its Git diff header")
    return path


def _validate_hunk(section: list[str], index: int) -> int:
    match = _HUNK_HEADER.fullmatch(section[index])
    if match is None:
        raise PatchPrecheckError("invalid hunk header")
    old_expected = int(match.group("old_count") or "1")
    new_expected = int(match.group("new_count") or "1")
    old_seen = 0
    new_seen = 0
    body_lines = 0
    index += 1
    while index < len(section) and not section[index].startswith("@@ "):
        line = section[index]
        if line == "\\ No newline at end of file":
            if body_lines == 0:
                raise PatchPrecheckError("newline marker has no preceding hunk content")
            index += 1
            continue
        if not line or line[0] not in {" ", "+", "-"}:
            raise PatchPrecheckError("hunk body is incomplete")
        body_lines += 1
        if line[0] in {" ", "-"}:
            old_seen += 1
        if line[0] in {" ", "+"}:
            new_seen += 1
        index += 1
    if body_lines == 0 or old_seen != old_expected or new_seen != new_expected:
        raise PatchPrecheckError("hunk line counts do not match its header")
    return index


def _validate_rename_or_copy(
    old_path: str,
    new_path: str,
    rename_from: str | None,
    rename_to: str | None,
    copy_from: str | None,
    copy_to: str | None,
    touched: set[str],
    allowed_paths: frozenset[str],
) -> None:
    if (rename_from is None) != (rename_to is None):
        raise PatchPrecheckError("rename metadata is incomplete")
    if (copy_from is None) != (copy_to is None):
        raise PatchPrecheckError("copy metadata is incomplete")
    if rename_from is not None and copy_from is not None:
        raise PatchPrecheckError("rename and copy metadata cannot be mixed")
    if rename_from is not None:
        if rename_from != old_path or rename_to != new_path:
            raise PatchPrecheckError("rename metadata does not match Git diff header")
        touched.update((rename_from, rename_to))
    if copy_from is not None:
        if copy_from != old_path or copy_to != new_path:
            raise PatchPrecheckError("copy metadata does not match Git diff header")
        touched.update((copy_from, copy_to))
    _require_in_closure(touched, allowed_paths)


def _require_in_closure(paths: set[str], allowed_paths: frozenset[str]) -> None:
    escaped = sorted(path for path in paths if path not in allowed_paths)
    if escaped:
        raise PatchPrecheckError("patch path is outside the declared closure")


__all__ = [
    "PatchPrecheckError",
    "PatchPrecheckResult",
    "precheck_unified_diff_patch",
]
