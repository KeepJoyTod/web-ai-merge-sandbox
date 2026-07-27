from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
from typing import Iterable

from .errors import BundleError, GitCommandError
from .models import DiffEntry, ObjectInfo, PreflightResult, Revision, TreeEntry


_OID_RE = re.compile(r"^[0-9a-f]+$")
_FORBIDDEN_REF_CHARS = set(" ~^:?*[\\")


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: bytes
    stderr: bytes


class GitRepository:
    def __init__(self, repo: Path, *, timeout_seconds: int = 30) -> None:
        git_path = shutil.which("git")
        if git_path is None:
            raise BundleError("Git executable was not found on PATH")
        self.git_executable = Path(git_path).resolve()
        self.timeout_seconds = timeout_seconds

        try:
            self.input_path = repo.resolve(strict=True)
        except OSError as exc:
            raise BundleError(f"Repository path cannot be resolved: {exc}") from exc
        if not self.input_path.is_dir():
            raise BundleError("Repository path must be a directory")

        git_dir_output = self._run(
            ["-C", os.fspath(self.input_path), "rev-parse", "--absolute-git-dir"],
            operation="discover repository",
            source_repo=False,
        ).stdout
        self.git_dir = Path(_single_line(git_dir_output, "Git directory")).resolve()

        common_output = self._run_source(
            ["rev-parse", "--path-format=absolute", "--git-common-dir"],
            operation="discover common Git directory",
        ).stdout
        self.common_git_dir = Path(
            _single_line(common_output, "common Git directory")
        ).resolve()
        self.is_bare = (
            _single_line(
                self._run_source(
                    ["rev-parse", "--is-bare-repository"],
                    operation="detect bare repository",
                ).stdout,
                "bare repository flag",
            )
            == "true"
        )
        self.worktree = None
        if not self.is_bare:
            worktree_output = self._run(
                ["-C", os.fspath(self.input_path), "rev-parse", "--show-toplevel"],
                operation="discover worktree",
                source_repo=False,
            ).stdout
            self.worktree = Path(_single_line(worktree_output, "worktree")).resolve()

        self.object_format = _single_line(
            self._run_source(
                ["rev-parse", "--show-object-format"],
                operation="detect object format",
            ).stdout,
            "object format",
        )
        if self.object_format not in {"sha1", "sha256"}:
            raise BundleError(f"Unsupported Git object format: {self.object_format}")
        self.oid_length = 40 if self.object_format == "sha1" else 64
        self.objects_dir = (self.common_git_dir / "objects").resolve()
        self.config_file = self.common_git_dir / "config"
        self.git_version = _single_line(
            self._run(["--version"], operation="read Git version", source_repo=False).stdout,
            "Git version",
        )
        self._object_info_cache: dict[str, ObjectInfo] = {}
        self._validate_read_only_repository()

    def _base_environment(self, *, literal_paths: bool) -> dict[str, str]:
        environment = {
            key: value
            for key, value in os.environ.items()
            if not key.upper().startswith("GIT_")
            and key.upper() not in {"SSH_ASKPASS", "DISPLAY"}
        }
        environment.update(
            {
                "GIT_ATTR_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_SYSTEM": os.devnull,
                "GIT_FLUSH": "1",
                "GIT_NO_LAZY_FETCH": "1",
                "GIT_NO_REPLACE_OBJECTS": "1",
                "GIT_OPTIONAL_LOCKS": "0",
                "GIT_PAGER": "cat",
                "GIT_TERMINAL_PROMPT": "0",
                "GCM_INTERACTIVE": "Never",
            }
        )
        if literal_paths:
            environment["GIT_LITERAL_PATHSPECS"] = "1"
        return environment

    def _run_source(
        self,
        arguments: list[str],
        *,
        operation: str,
        allowed_returncodes: tuple[int, ...] = (0,),
        literal_paths: bool = True,
        stdout_limit: int = 8 * 1024 * 1024,
    ) -> CommandResult:
        return self._run(
            [f"--git-dir={self.git_dir}", *arguments],
            operation=operation,
            source_repo=False,
            allowed_returncodes=allowed_returncodes,
            literal_paths=literal_paths,
            stdout_limit=stdout_limit,
        )

    def _run(
        self,
        arguments: list[str],
        *,
        operation: str,
        source_repo: bool,
        allowed_returncodes: tuple[int, ...] = (0,),
        literal_paths: bool = True,
        stdout_limit: int = 8 * 1024 * 1024,
        environment_overrides: dict[str, str] | None = None,
    ) -> CommandResult:
        del source_repo  # The flag documents that no subprocess cwd points at the source.
        command = [
            os.fspath(self.git_executable),
            "--no-pager",
            "--no-replace-objects",
            *arguments,
        ]
        environment = self._base_environment(literal_paths=literal_paths)
        if environment_overrides:
            environment.update(environment_overrides)
        result = _run_bounded(
            command,
            environment=environment,
            timeout_seconds=self.timeout_seconds,
            stdout_limit=stdout_limit,
            stderr_limit=1 * 1024 * 1024,
            operation=operation,
        )
        if result.returncode not in allowed_returncodes:
            raise GitCommandError(operation, result.returncode, result.stderr)
        return result

    def _validate_read_only_repository(self) -> None:
        shallow = _single_line(
            self._run_source(
                ["rev-parse", "--is-shallow-repository"],
                operation="detect shallow repository",
            ).stdout,
            "shallow repository flag",
        )
        if shallow == "true":
            raise BundleError("Shallow repositories are not supported")

        replace_refs = self._run_source(
            ["for-each-ref", "--format=%(refname)", "refs/replace/"],
            operation="detect replacement refs",
            stdout_limit=256 * 1024,
        ).stdout.strip()
        if replace_refs:
            raise BundleError("Git replace refs are not supported")

        grafts = self.common_git_dir / "info" / "grafts"
        if grafts.is_file() and grafts.stat().st_size:
            raise BundleError("Git grafts are not supported")
        alternates = self.objects_dir / "info" / "alternates"
        if alternates.is_file() and alternates.stat().st_size:
            raise BundleError("Git object alternates are not supported for source repositories")

        partial_clone = self.config_values("extensions.partialClone")
        promisor = self.config_key_names(r"^remote\..*\.promisor$")
        if partial_clone or promisor:
            raise BundleError("Partial or promisor repositories are not supported")

    def resolve_revision(self, requested: str) -> Revision:
        candidate = self._select_exact_ref(requested)
        expression = f"{candidate}^{{commit}}"
        result = self._run_source(
            ["rev-parse", "--verify", "--end-of-options", expression],
            operation=f"resolve revision {requested!r}",
            allowed_returncodes=(0, 1, 128),
            stdout_limit=4 * 1024,
        )
        if result.returncode != 0:
            raise BundleError(f"Cannot resolve ref or commit revision: {requested}")
        commit = _single_line(result.stdout, "commit OID")
        self._validate_oid(commit)
        tree = _single_line(
            self._run_source(
                ["rev-parse", "--verify", "--end-of-options", f"{commit}^{{tree}}"],
                operation="resolve commit tree",
                stdout_limit=4 * 1024,
            ).stdout,
            "tree OID",
        )
        self._validate_oid(tree)
        return Revision(requested=requested, commit=commit, tree=tree)

    def _select_exact_ref(self, requested: str) -> str:
        _validate_ref_input(requested)
        if len(requested) == self.oid_length and _OID_RE.fullmatch(requested.lower()):
            return requested.lower()
        if requested.startswith("refs/"):
            return requested

        candidates = (
            f"refs/heads/{requested}",
            f"refs/tags/{requested}",
            f"refs/remotes/{requested}",
        )
        resolved = [candidate for candidate in candidates if self._exact_ref_exists(candidate)]
        if not resolved:
            raise BundleError(
                f"Cannot resolve ref '{requested}'; use a full commit OID or exact refs/... name"
            )
        if len(resolved) > 1:
            raise BundleError(f"Ambiguous ref '{requested}'; use an exact refs/... name")
        return resolved[0]

    def _exact_ref_exists(self, refname: str) -> bool:
        result = self._run_source(
            ["show-ref", "--verify", "--quiet", refname],
            operation="verify exact ref",
            allowed_returncodes=(0, 1),
            stdout_limit=1_024,
        )
        return result.returncode == 0

    def merge_bases(self, left_oid: str, right_oid: str) -> list[str]:
        result = self._run_source(
            ["merge-base", "--all", left_oid, right_oid],
            operation="compute merge bases",
            allowed_returncodes=(0, 1),
            stdout_limit=256 * 1024,
        )
        bases = [line for line in result.stdout.decode("ascii").splitlines() if line]
        for oid in bases:
            self._validate_oid(oid)
        return bases

    def is_ancestor(self, ancestor_oid: str, descendant_oid: str) -> bool:
        result = self._run_source(
            ["merge-base", "--is-ancestor", ancestor_oid, descendant_oid],
            operation="verify ancestry",
            allowed_returncodes=(0, 1),
            stdout_limit=1_024,
        )
        return result.returncode == 0

    def changed_entries(self, base_oid: str, side_oid: str) -> list[DiffEntry]:
        result = self._run_source(
            [
                "diff",
                "--raw",
                "-z",
                "--no-abbrev",
                "--no-color",
                "--no-ext-diff",
                "--no-textconv",
                "--diff-algorithm=histogram",
                "--find-renames=50%",
                "-l",
                "1000",
                base_oid,
                side_oid,
                "--",
            ],
            operation="enumerate changed paths",
            stdout_limit=16 * 1024 * 1024,
        )
        return _parse_raw_diff(result.stdout, self.oid_length)

    def tree_entry(self, commit_oid: str, path: str) -> TreeEntry | None:
        result = self._run_source(
            ["ls-tree", "-z", "--full-tree", commit_oid, "--", path],
            operation="read tree entry",
            stdout_limit=64 * 1024,
        )
        return _parse_single_tree_entry(result.stdout)

    def attribute_entries(
        self, commit_oid: str, attribute_paths: Iterable[str]
    ) -> list[TreeEntry]:
        selected = sorted(set(attribute_paths))
        if not selected:
            return []
        if sum(len(path) + 1 for path in selected) > 16_000:
            raise BundleError("Relevant .gitattributes paths exceed the command-line limit")
        result = self._run_source(
            [
                "ls-tree",
                "-z",
                "--full-tree",
                commit_oid,
                "--",
                *selected,
            ],
            operation="enumerate committed attributes",
            stdout_limit=2 * 1024 * 1024,
        )
        return _parse_tree_entries(result.stdout)

    def check_attributes(
        self,
        commit_oid: str,
        paths: Iterable[str],
        attributes: Iterable[str],
    ) -> dict[str, dict[str, str]]:
        """Read effective committed attributes without consulting a worktree."""

        self._validate_oid(commit_oid)
        selected_paths = sorted(set(paths))
        selected_attributes = tuple(dict.fromkeys(attributes))
        if not selected_paths or not selected_attributes:
            return {}
        if sum(len(path) + 1 for path in selected_paths) > 16_000:
            raise BundleError("Attribute query paths exceed the command-line limit")
        if any(
            not attribute
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", attribute)
            for attribute in selected_attributes
        ):
            raise BundleError("Attribute query contains an unsafe attribute name")
        result = self._run_source(
            [
                "check-attr",
                "-z",
                "--source",
                commit_oid,
                *selected_attributes,
                "--",
                *selected_paths,
            ],
            operation="read effective committed attributes",
            stdout_limit=2 * 1024 * 1024,
        )
        fields = result.stdout.split(b"\0")
        if fields and fields[-1] == b"":
            fields.pop()
        if len(fields) % 3:
            raise BundleError("Git returned malformed attribute records")
        records: dict[str, dict[str, str]] = {path: {} for path in selected_paths}
        expected_paths = set(selected_paths)
        expected_attributes = set(selected_attributes)
        for offset in range(0, len(fields), 3):
            try:
                path, attribute, value = (
                    field.decode("utf-8", errors="strict")
                    for field in fields[offset : offset + 3]
                )
            except UnicodeDecodeError as error:
                raise BundleError("Git returned a non-UTF-8 attribute record") from error
            if path not in expected_paths or attribute not in expected_attributes:
                raise BundleError("Git returned an unexpected attribute record")
            if attribute in records[path]:
                raise BundleError("Git returned a duplicate attribute record")
            records[path][attribute] = value
        for path, values in records.items():
            if set(values) != expected_attributes:
                raise BundleError(f"Git omitted effective attributes for {path}")
        return records

    def object_info(self, oid: str) -> ObjectInfo:
        cached = self._object_info_cache.get(oid)
        if cached is not None:
            return cached
        self._validate_oid(oid)
        object_type = _single_line(
            self._run_source(
                ["cat-file", "-t", oid],
                operation="read object type",
                stdout_limit=1_024,
            ).stdout,
            "object type",
        )
        size_text = _single_line(
            self._run_source(
                ["cat-file", "-s", oid],
                operation="read object size",
                stdout_limit=1_024,
            ).stdout,
            "object size",
        )
        try:
            size = int(size_text)
        except ValueError as exc:
            raise BundleError("Git returned an invalid object size") from exc
        info = ObjectInfo(oid=oid, object_type=object_type, size=size)
        self._object_info_cache[oid] = info
        return info

    def read_blob(self, oid: str, expected_size: int) -> bytes:
        result = self._run_source(
            ["cat-file", "blob", oid],
            operation="read blob content",
            stdout_limit=expected_size + 1,
        )
        if len(result.stdout) != expected_size:
            raise BundleError(f"Blob {oid} size changed while it was being read")
        return result.stdout

    def patch(
        self,
        base_oid: str,
        side_oid: str,
        paths: Iterable[str],
        *,
        stdout_limit: int = 32 * 1024 * 1024,
    ) -> bytes:
        selected = sorted(set(paths))
        if not selected:
            return b""
        if type(stdout_limit) is not int or not 1 <= stdout_limit <= 32 * 1024 * 1024:
            raise BundleError("Patch stdout limit must be between 1 and 33554432 bytes")
        if sum(len(path) + 1 for path in selected) > 16_000:
            raise BundleError("Selected paths exceed the safe command-line size limit")
        result = self._run_source(
            [
                "diff",
                "--patch",
                "--full-index",
                "--no-color",
                "--no-ext-diff",
                "--no-textconv",
                "--text",
                "--diff-algorithm=histogram",
                "--find-renames=50%",
                "-l",
                "1000",
                base_oid,
                side_oid,
                "--",
                *selected,
            ],
            operation="generate filtered patch",
            stdout_limit=stdout_limit,
        )
        return result.stdout

    def history(
        self,
        base_oid: str,
        side_oid: str,
        limit: int,
        paths: Iterable[str] | None = None,
    ) -> tuple[list[dict[str, object]], bool]:
        selected_paths = None if paths is None else sorted(set(paths))
        if selected_paths is not None and not selected_paths:
            return [], False
        if selected_paths is not None and sum(len(path) + 1 for path in selected_paths) > 16_000:
            raise BundleError("History path scope exceeds the command-line size limit")
        arguments = [
            "rev-list",
            "--reverse",
            "--topo-order",
            f"--max-count={limit + 1}",
            f"{base_oid}..{side_oid}",
        ]
        if selected_paths is not None:
            arguments.extend(["--", *selected_paths])
        result = self._run_source(
            arguments,
            operation="enumerate side history",
            stdout_limit=2 * 1024 * 1024,
        )
        commits = [line for line in result.stdout.decode("ascii").splitlines() if line]
        truncated = len(commits) > limit
        commits = commits[:limit]
        records: list[dict[str, object]] = []
        for oid in commits:
            self._validate_oid(oid)
            detail = self._run_source(
                [
                    "show",
                    "-s",
                    "--no-show-signature",
                    "--no-notes",
                    "--no-use-mailmap",
                    "--format=%H%x00%P%x00%cI%x00%s%x00",
                    oid,
                ],
                operation="read commit history metadata",
                stdout_limit=64 * 1024,
            ).stdout
            fields = detail.rstrip(b"\n").split(b"\x00")
            if len(fields) < 5:
                raise BundleError("Git returned malformed commit history metadata")
            subject = fields[3].decode("utf-8", errors="replace")[:500]
            records.append(
                {
                    "commit": fields[0].decode("ascii"),
                    "parents": fields[1].decode("ascii").split(),
                    "committed_at": fields[2].decode("ascii"),
                    "subject": subject,
                    "untrusted": True,
                }
            )
        return records, truncated

    def config_values(self, key: str) -> list[str]:
        if not self.config_file.is_file():
            return []
        result = self._run(
            [
                "config",
                "--file",
                os.fspath(self.config_file),
                "--no-includes",
                "--get-all",
                key,
            ],
            operation=f"read allowlisted config {key}",
            source_repo=False,
            allowed_returncodes=(0, 1),
            stdout_limit=64 * 1024,
        )
        if result.returncode == 1:
            return []
        return result.stdout.decode("utf-8", errors="replace").splitlines()

    def config_key_names(self, expression: str) -> list[str]:
        if not self.config_file.is_file():
            return []
        result = self._run(
            [
                "config",
                "--file",
                os.fspath(self.config_file),
                "--no-includes",
                "--name-only",
                "--get-regexp",
                expression,
            ],
            operation="detect config key names",
            source_repo=False,
            allowed_returncodes=(0, 1),
            stdout_limit=256 * 1024,
        )
        if result.returncode == 1:
            return []
        return result.stdout.decode("utf-8", errors="replace").splitlines()

    def isolated_preflight(
        self,
        left_oid: str,
        right_oid: str,
        strategy_options: tuple[str, ...],
        safe_config: dict[str, str],
        *,
        base_oid: str | None = None,
        nul_terminated: bool = False,
        include_result_patch: bool = False,
    ) -> PreflightResult:
        if base_oid is not None:
            self._validate_oid(base_oid)
        if type(nul_terminated) is not bool:
            raise BundleError("NUL-terminated merge-tree mode must be a boolean")
        if type(include_result_patch) is not bool:
            raise BundleError("result patch export mode must be a boolean")
        if os.pathsep in os.fspath(self.objects_dir):
            raise BundleError("Repository object path cannot be encoded as an alternate")
        with tempfile.TemporaryDirectory(prefix="ai-merge-preflight-") as temporary:
            root = Path(temporary)
            templates = root / "empty-template"
            templates.mkdir()
            bare = root / "isolated.git"
            self._run(
                [
                    "init",
                    "--bare",
                    f"--object-format={self.object_format}",
                    f"--template={templates}",
                    os.fspath(bare),
                ],
                operation="initialize isolated preflight repository",
                source_repo=False,
                stdout_limit=64 * 1024,
            )
            arguments: list[str] = []
            for key, value in sorted(safe_config.items()):
                arguments.extend(["-c", f"{key}={value}"])
            arguments.extend(
                [
                    f"--git-dir={bare}",
                    "merge-tree",
                    "--write-tree",
                    "--messages",
                ]
            )
            if base_oid is not None:
                arguments.extend(["--merge-base", base_oid])
            if nul_terminated:
                arguments.append("-z")
            for option in strategy_options:
                arguments.extend(["-X", option])
            arguments.extend([left_oid, right_oid])
            isolated_environment = {
                "GIT_ALTERNATE_OBJECT_DIRECTORIES": os.fspath(self.objects_dir),
                "GIT_OBJECT_DIRECTORY": os.fspath(bare / "objects"),
                "LANG": "C",
                "LC_ALL": "C",
            }
            result = self._run(
                arguments,
                operation="run isolated merge preflight",
                source_repo=False,
                allowed_returncodes=(0, 1, 128, 129),
                stdout_limit=8 * 1024 * 1024,
                environment_overrides=isolated_environment,
            )
            result_tree = None
            separator = b"\0" if nul_terminated else b"\n"
            first_record = result.stdout.split(separator, 1)[0] if result.stdout else b""
            try:
                first_line = first_record.decode("ascii", errors="strict")
            except UnicodeDecodeError:
                first_line = ""
            if len(first_line) == self.oid_length and _OID_RE.fullmatch(first_line):
                result_tree = first_line
            if result_tree is not None:
                object_type = _single_line(
                    self._run(
                        [f"--git-dir={bare}", "cat-file", "-t", result_tree],
                        operation="verify isolated merge result tree",
                        source_repo=False,
                        stdout_limit=1_024,
                        environment_overrides=isolated_environment,
                    ).stdout,
                    "isolated merge result object type",
                )
                if object_type != "tree":
                    result_tree = None
                else:
                    self._run(
                        [
                            f"--git-dir={bare}",
                            "fsck",
                            "--no-dangling",
                            "--no-progress",
                            result_tree,
                        ],
                        operation="verify isolated merge result connectivity",
                        source_repo=False,
                        stdout_limit=1 * 1024 * 1024,
                        environment_overrides=isolated_environment,
                    )
            if result.returncode == 0 and result_tree is not None:
                status = "clean"
            elif result.returncode == 1 and result_tree is not None:
                status = "conflicted"
            else:
                status = "error"
            error = "ISOLATED_MERGE_TREE_ERROR" if status == "error" else None
            result_patch = None
            if include_result_patch and status == "clean" and result_tree is not None:
                result_patch = self._run(
                    [
                        f"--git-dir={bare}",
                        "diff",
                        "--patch",
                        "--full-index",
                        "--no-color",
                        "--no-ext-diff",
                        "--no-textconv",
                        "--text",
                        "--diff-algorithm=histogram",
                        "--find-renames=50%",
                        "-l",
                        "1000",
                        left_oid,
                        result_tree,
                        "--",
                    ],
                    operation="export isolated merge result patch",
                    source_repo=False,
                    stdout_limit=8 * 1024 * 1024,
                    environment_overrides=isolated_environment,
                ).stdout
            return PreflightResult(
                status=status,
                exit_code=result.returncode,
                result_tree_oid=result_tree,
                output=result.stdout if status in {"clean", "conflicted"} else b"",
                execution_mode="isolated_temporary_object_database",
                error=error,
                result_patch=result_patch,
            )

    def assert_revision_stable(self, revision: Revision) -> None:
        current = self.resolve_revision(revision.requested)
        if current.commit != revision.commit or current.tree != revision.tree:
            raise BundleError(
                f"Ref '{revision.requested}' changed while the bundle was being built"
            )

    def _validate_oid(self, oid: str) -> None:
        if len(oid) != self.oid_length or not _OID_RE.fullmatch(oid):
            raise BundleError(f"Git returned an invalid {self.object_format} object ID")


def _validate_ref_input(value: str) -> None:
    if not value:
        raise BundleError("Ref must not be empty")
    if value.startswith("-"):
        raise BundleError("Ref must not start with '-'")
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise BundleError("Ref contains a control character")
    if ".." in value or "@{" in value or any(character in _FORBIDDEN_REF_CHARS for character in value):
        raise BundleError("Revision expressions and invalid ref characters are not accepted")


def _single_line(content: bytes, label: str) -> str:
    lines = content.decode("utf-8", errors="strict").splitlines()
    if len(lines) != 1 or not lines[0]:
        raise BundleError(f"Git returned an invalid {label}")
    return lines[0]


def _decode_git_path(raw: bytes) -> str:
    try:
        return raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise BundleError("Non-UTF-8 Git paths are unsupported in bundle v1") from exc


def _parse_raw_diff(content: bytes, oid_length: int) -> list[DiffEntry]:
    fields = content.split(b"\x00")
    entries: list[DiffEntry] = []
    index = 0
    while index < len(fields) and fields[index]:
        header = fields[index]
        index += 1
        if not header.startswith(b":"):
            raise BundleError("Git returned malformed raw diff data")
        metadata = header[1:].split()
        if len(metadata) != 5:
            raise BundleError("Git returned malformed raw diff metadata")
        old_mode, new_mode, old_oid_raw, new_oid_raw, status_raw = metadata
        if index >= len(fields):
            raise BundleError("Git raw diff is missing a path")
        first_path = _decode_git_path(fields[index])
        index += 1
        status = status_raw.decode("ascii")
        old_path = first_path
        new_path = first_path
        if status.startswith(("R", "C")):
            if index >= len(fields):
                raise BundleError("Git rename record is missing its destination")
            new_path = _decode_git_path(fields[index])
            index += 1
        old_oid = old_oid_raw.decode("ascii")
        new_oid = new_oid_raw.decode("ascii")
        if len(old_oid) != oid_length or len(new_oid) != oid_length:
            raise BundleError("Git raw diff returned an invalid object ID")
        entries.append(
            DiffEntry(
                status=status,
                old_mode=old_mode.decode("ascii"),
                new_mode=new_mode.decode("ascii"),
                old_oid=None if set(old_oid) == {"0"} else old_oid,
                new_oid=None if set(new_oid) == {"0"} else new_oid,
                old_path=None if status.startswith("A") else old_path,
                new_path=None if status.startswith("D") else new_path,
            )
        )
    return entries


def _parse_tree_entries(content: bytes) -> list[TreeEntry]:
    entries: list[TreeEntry] = []
    for record in (item for item in content.split(b"\x00") if item):
        try:
            metadata, raw_path = record.split(b"\t", 1)
            mode, object_type, oid = metadata.decode("ascii").split()
        except (ValueError, UnicodeDecodeError) as exc:
            raise BundleError("Git returned malformed tree data") from exc
        entries.append(
            TreeEntry(
                mode=mode,
                object_type=object_type,
                oid=oid,
                path=_decode_git_path(raw_path),
            )
        )
    return entries


def _parse_single_tree_entry(content: bytes) -> TreeEntry | None:
    entries = _parse_tree_entries(content)
    if len(entries) > 1:
        raise BundleError("Exact tree lookup returned multiple entries")
    return entries[0] if entries else None


def _run_bounded(
    command: list[str],
    *,
    environment: dict[str, str],
    timeout_seconds: int,
    stdout_limit: int,
    stderr_limit: int,
    operation: str,
) -> CommandResult:
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=environment,
            shell=False,
            creationflags=creationflags,
        )
    except OSError as exc:
        raise BundleError(f"Cannot start Git operation '{operation}': {exc}") from exc
    stdout = bytearray()
    stderr = bytearray()
    overflow: list[str] = []

    def consume(stream: object, target: bytearray, limit: int, name: str) -> None:
        assert hasattr(stream, "read")
        while True:
            chunk = stream.read(64 * 1024)
            if not chunk:
                break
            if len(target) + len(chunk) > limit:
                overflow.append(name)
                process.kill()
                break
            target.extend(chunk)

    assert process.stdout is not None and process.stderr is not None
    threads = (
        threading.Thread(target=consume, args=(process.stdout, stdout, stdout_limit, "stdout")),
        threading.Thread(target=consume, args=(process.stderr, stderr, stderr_limit, "stderr")),
    )
    for thread in threads:
        thread.start()
    try:
        returncode = process.wait(timeout=timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        process.kill()
        process.wait()
        raise BundleError(f"Git operation '{operation}' timed out") from exc
    finally:
        for thread in threads:
            thread.join(timeout=5)
        process.stdout.close()
        process.stderr.close()
    if overflow:
        raise BundleError(
            f"Git operation '{operation}' exceeded the bounded {overflow[0]} limit"
        )
    return CommandResult(returncode=returncode, stdout=bytes(stdout), stderr=bytes(stderr))
