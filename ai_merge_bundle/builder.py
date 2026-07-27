from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from pathlib import PurePosixPath
import re
from typing import Any
import uuid

from . import __version__
from .artifacts import BundleWorkspace
from .errors import BundleError
from .gitrepo import GitRepository
from .intent import load_intent
from .models import DiffEntry, PreflightResult, Revision, TreeEntry
from .policy import (
    is_lfs_pointer,
    portable_collision_key,
    secret_match_reason,
    selector_matches,
    sensitive_path_reason,
    text_content_reason,
    unsafe_repository_path_reason,
    validate_selector,
)
from .prompt import render_prompt


DEFAULT_MAX_FILES = 200
DEFAULT_MAX_BLOB_BYTES = 256 * 1024
DEFAULT_MAX_TOTAL_BLOB_BYTES = 16 * 1024 * 1024
DEFAULT_HISTORY_LIMIT = 100
MAX_ATTRIBUTES_FILES = 100

_SAFE_LOCAL_CONFIG: dict[str, re.Pattern[str]] = {
    "core.ignorecase": re.compile(r"^(?:true|false)$", re.IGNORECASE),
    "core.symlinks": re.compile(r"^(?:true|false)$", re.IGNORECASE),
    "diff.algorithm": re.compile(r"^(?:default|myers|minimal|patience|histogram)$"),
    "diff.renames": re.compile(r"^(?:true|false|copies)$", re.IGNORECASE),
    "diff.renamelimit": re.compile(r"^[0-9]{1,9}$"),
    "merge.directoryrenames": re.compile(r"^(?:true|false|conflict)$", re.IGNORECASE),
    "merge.renames": re.compile(r"^(?:true|false)$", re.IGNORECASE),
    "merge.renamelimit": re.compile(r"^[0-9]{1,9}$"),
    "merge.renormalize": re.compile(r"^(?:true|false)$", re.IGNORECASE),
    "merge.verbosity": re.compile(r"^[0-9]{1,2}$"),
}
_PREFLIGHT_CONFIG_KEYS = {
    "merge.directoryrenames",
    "merge.renames",
    "merge.renamelimit",
    "merge.renormalize",
    "merge.verbosity",
}
_STRATEGY_OPTION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._%+=,/:-]{0,199}$")


@dataclass(frozen=True)
class BuildOptions:
    repo: Path
    left: str
    right: str
    output: Path
    base: str | None = None
    paths: tuple[str, ...] = ()
    intent_file: Path | None = None
    strategy_options: tuple[str, ...] = ()
    max_files: int = DEFAULT_MAX_FILES
    max_blob_bytes: int = DEFAULT_MAX_BLOB_BYTES
    max_total_blob_bytes: int = DEFAULT_MAX_TOTAL_BLOB_BYTES
    history_limit: int = DEFAULT_HISTORY_LIMIT


@dataclass
class CaptureResult:
    entries: dict[str, list[DiffEntry]]
    changes: dict[str, list[dict[str, Any]]]
    selected_paths: set[str]
    included_paths: set[str]
    snapshots: dict[str, dict[str, bytes]]
    exclusions: list[dict[str, Any]]
    out_of_scope_count: int


def build_bundle(options: BuildOptions) -> Path:
    output = Path(options.output)
    if output.exists():
        raise BundleError(f"Output path already exists: {output}")
    _validate_limits(options)
    selectors = tuple(dict.fromkeys(validate_selector(path) for path in options.paths))
    strategy_options = _validate_strategy_options(options.strategy_options)
    intent_data, intent_validation = load_intent(
        Path(options.intent_file) if options.intent_file is not None else None
    )

    repository = GitRepository(Path(options.repo))
    left = repository.resolve_revision(options.left)
    right = repository.resolve_revision(options.right)
    merge_bases = repository.merge_bases(left.commit, right.commit)
    if not merge_bases:
        raise BundleError("No merge base exists between left and right")
    if len(merge_bases) != 1:
        raise BundleError(
            "Multiple merge bases are ambiguous in bundle v1; a single explicit base "
            "cannot reproduce Git ort's virtual merge base"
        )
    base = _select_base(repository, options.base, merge_bases[0], left, right)

    protected_roots = [repository.git_dir, repository.common_git_dir]
    if repository.worktree is not None:
        protected_roots.append(repository.worktree)
    warnings: list[dict[str, Any]] = []

    with BundleWorkspace(output, protected_roots) as workspace:
        capture = _capture_changes(
            repository,
            base,
            left,
            right,
            selectors,
            max_files=options.max_files,
            max_blob_bytes=options.max_blob_bytes,
            max_total_blob_bytes=options.max_total_blob_bytes,
        )
        for side in ("base", "left", "right"):
            workspace.ensure_directory(f"snapshots/{side}")
            for path, content in capture.snapshots[side].items():
                workspace.write_bytes(f"snapshots/{side}/{path}", content)

        left_patch = repository.patch(base.commit, left.commit, capture.included_paths)
        right_patch = repository.patch(base.commit, right.commit, capture.included_paths)
        workspace.write_bytes("diffs/left.patch", left_patch)
        workspace.write_bytes("diffs/right.patch", right_patch)

        history_paths = capture.selected_paths if selectors else None
        left_history, left_history_truncated = repository.history(
            base.commit,
            left.commit,
            options.history_limit,
            history_paths,
        )
        right_history, right_history_truncated = repository.history(
            base.commit,
            right.commit,
            options.history_limit,
            history_paths,
        )
        left_history = _sanitize_history(left_history, warnings)
        right_history = _sanitize_history(right_history, warnings)
        for side, truncated in (
            ("left", left_history_truncated),
            ("right", right_history_truncated),
        ):
            if truncated:
                warnings.append(
                    _diagnostic(
                        "HISTORY_TRUNCATED",
                        f"{side} history exceeded history_limit={options.history_limit}.",
                        blocking=True,
                    )
                )
        workspace.write_jsonl("history/left.jsonl", left_history)
        workspace.write_jsonl("history/right.jsonl", right_history)

        local_config, preflight_config = _capture_allowlisted_config(repository, warnings)
        attributes, attributes_complete, attribute_driver_names = _capture_attributes(
            repository,
            workspace,
            {"base": base, "left": left, "right": right},
            capture.selected_paths,
            max_blob_bytes=options.max_blob_bytes,
            warnings=warnings,
        )
        configured_driver_keys = repository.config_key_names(r"^merge\..*\.driver$")
        custom_drivers = sorted(set(configured_driver_keys) | attribute_driver_names)
        if custom_drivers:
            warnings.append(
                _diagnostic(
                    "CUSTOM_MERGE_DRIVER_NOT_EXECUTED",
                    "Custom merge driver names were detected but their commands were not "
                    "loaded or executed in the isolated preflight.",
                    blocking=True,
                )
            )

        try:
            preflight = repository.isolated_preflight(
                left.commit,
                right.commit,
                strategy_options,
                preflight_config,
            )
        except BundleError:
            preflight = PreflightResult(
                status="not_run",
                exit_code=None,
                result_tree_oid=None,
                output=b"",
                execution_mode="unavailable",
                error="ISOLATED_PREFLIGHT_UNAVAILABLE",
            )
        preflight_raw_output_included = not selectors
        workspace.write_text(
            "merge/preflight.txt",
            _render_preflight(
                preflight,
                include_raw_output=preflight_raw_output_included,
            ),
        )
        workspace.write_json("intent.json", intent_data)

        ai_contract = _build_ai_contract(
            intent_validation=intent_validation,
            exclusions=capture.exclusions,
            out_of_scope_count=capture.out_of_scope_count,
            attributes_complete=attributes_complete,
            custom_drivers=custom_drivers,
            preflight=preflight,
            history_truncated=left_history_truncated or right_history_truncated,
        )
        refs = _refs_manifest(base, left, right, explicit_base=options.base is not None)
        workspace.write_text(
            "prompt.md",
            render_prompt(
                refs=refs,
                ai_contract=ai_contract,
                intent_validation=intent_validation,
            ),
        )

        artifacts = {
            "intent": "intent.json",
            "prompt": "prompt.md",
            "base_to_left_diff": "diffs/left.patch",
            "base_to_right_diff": "diffs/right.patch",
            "left_history": "history/left.jsonl",
            "right_history": "history/right.jsonl",
            "merge_preflight": "merge/preflight.txt",
            "snapshots_root": "snapshots",
            "attributes_root": "config/gitattributes",
        }
        integrity = workspace.integrity(exclude=("manifest.json",))
        manifest = {
            "schema_version": 1,
            "bundle_id": str(uuid.uuid4()),
            "generator": {
                "name": "ai-merge-bundle",
                "version": __version__,
                "python_version": _python_version(),
                "git_version": repository.git_version,
            },
            "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "repository": {
                "display_name": repository.input_path.name,
                "object_format": repository.object_format,
                "is_bare": repository.is_bare,
                "is_shallow": False,
                "is_partial_clone": False,
                "replace_refs_present": False,
                "source": "committed_objects_only",
                "display_name_source": "source_directory_basename",
                "absolute_local_path_disclosed": False,
            },
            "refs": refs,
            "merge_bases": merge_bases,
            "merge": {
                "strategy": "ort",
                "strategy_options": list(strategy_options),
                "multiple_merge_bases_supported": False,
                "preflight": {
                    "status": preflight.status,
                    "exit_code": preflight.exit_code,
                    "result_tree": preflight.result_tree_oid,
                    "artifact": "merge/preflight.txt",
                    "execution_mode": preflight.execution_mode,
                    "object_write_target": "temporary_object_database_only",
                    "custom_merge_drivers_executed": False,
                    "default_git_semantics": False,
                    "semantic_scope": "controlled_ort_without_external_drivers",
                    "error": preflight.error,
                    "raw_output_included": preflight_raw_output_included,
                    "raw_output_scope": (
                        "whole_merge"
                        if preflight_raw_output_included
                        else "omitted_for_path_disclosure_boundary"
                    ),
                },
            },
            "selection": {
                "requested_paths": list(selectors),
                "match_mode": "literal_file_or_directory_prefix",
                "changed_path_basis": "union_base_to_left_and_base_to_right",
                "selected_path_count": len(capture.selected_paths),
                "included_content_path_count": len(capture.included_paths),
                "out_of_scope_changed_path_count": capture.out_of_scope_count,
                "out_of_scope_metadata_disclosed": False if selectors else True,
                "whole_merge_coverage": (
                    "complete"
                    if not capture.exclusions and capture.out_of_scope_count == 0
                    else "partial"
                ),
            },
            "changes": capture.changes,
            "history": {
                "requested_limit_per_side": options.history_limit,
                "scope": "selected_paths" if selectors else "all_side_commits",
                "left": {
                    "captured_count": len(left_history),
                    "truncated": left_history_truncated,
                    "artifact": "history/left.jsonl",
                },
                "right": {
                    "captured_count": len(right_history),
                    "truncated": right_history_truncated,
                    "artifact": "history/right.jsonl",
                },
            },
            "config": {
                "captured_local_allowlist": local_config,
                "ignored_config_scopes": [
                    "system",
                    "global",
                    "include files",
                    "worktree config",
                ],
                "diff_options": [
                    "--no-ext-diff",
                    "--no-textconv",
                    "--text",
                    "--diff-algorithm=histogram",
                    "--find-renames=50%",
                    "--rename-limit=1000",
                    "--full-index",
                ],
                "diff_config_effect": "recorded_allowlist_but_overridden_by_cli",
                "attributes_capture": "complete" if attributes_complete else "partial",
                "attributes_scope": "selected_paths_and_ancestors",
                "attributes": attributes,
                "custom_merge_driver_keys": custom_drivers,
                "hooks_executed": False,
                "external_filters_executed": False,
            },
            "artifacts": artifacts,
            "artifact_integrity": integrity,
            "exclusions": capture.exclusions,
            "warnings": warnings,
            "intent": {
                "mode": "provided" if intent_validation == "valid" else "template",
                "validation": intent_validation,
                "artifact": "intent.json",
                "untrusted_input": True,
            },
            "ai_contract": ai_contract,
            "integrity": {
                "hash_algorithm": "sha256",
                "artifact_count": len(integrity),
                "all_present_artifacts_verified": True,
                "manifest_self_hash": None,
            },
        }

        repository.assert_revision_stable(left)
        repository.assert_revision_stable(right)
        if options.base is not None:
            repository.assert_revision_stable(base)
        workspace.write_json("manifest.json", manifest)
        repository.assert_revision_stable(left)
        repository.assert_revision_stable(right)
        if options.base is not None:
            repository.assert_revision_stable(base)
        workspace.commit()
    return output.resolve()


def _validate_limits(options: BuildOptions) -> None:
    limits = {
        "max_files": (options.max_files, 1, 1_000),
        "max_blob_bytes": (options.max_blob_bytes, 1, 4 * 1024 * 1024),
        "max_total_blob_bytes": (
            options.max_total_blob_bytes,
            1,
            128 * 1024 * 1024,
        ),
        "history_limit": (options.history_limit, 1, 1_000),
    }
    for name, (value, minimum, maximum) in limits.items():
        if not isinstance(value, int) or not minimum <= value <= maximum:
            raise BundleError(f"{name} must be between {minimum} and {maximum}")


def _validate_strategy_options(values: tuple[str, ...]) -> tuple[str, ...]:
    result = tuple(dict.fromkeys(values))
    for value in result:
        if not _STRATEGY_OPTION.fullmatch(value):
            raise BundleError(f"Unsafe or unsupported strategy option: {value!r}")
    return result


def _select_base(
    repository: GitRepository,
    requested: str | None,
    unique_merge_base: str,
    left: Revision,
    right: Revision,
) -> Revision:
    if requested is None:
        revision = repository.resolve_revision(unique_merge_base)
        return Revision(requested="auto", commit=revision.commit, tree=revision.tree)
    explicit = repository.resolve_revision(requested)
    if not repository.is_ancestor(explicit.commit, left.commit) or not repository.is_ancestor(
        explicit.commit, right.commit
    ):
        raise BundleError("Explicit base must be an ancestor of both left and right")
    if explicit.commit != unique_merge_base:
        raise BundleError("Explicit base must equal the unique best merge base")
    return explicit


def _capture_changes(
    repository: GitRepository,
    base: Revision,
    left: Revision,
    right: Revision,
    selectors: tuple[str, ...],
    *,
    max_files: int,
    max_blob_bytes: int,
    max_total_blob_bytes: int,
) -> CaptureResult:
    entries = {
        "left": repository.changed_entries(base.commit, left.commit),
        "right": repository.changed_entries(base.commit, right.commit),
    }
    all_paths = {
        path for side_entries in entries.values() for entry in side_entries for path in entry.paths
    }
    if len(all_paths) > max_files:
        raise BundleError(
            f"Changed path count {len(all_paths)} exceeds max_files={max_files}; narrow the merge"
        )
    selected_paths: set[str] = set()
    for side_entries in entries.values():
        for entry in side_entries:
            if any(selector_matches(path, selectors) for path in entry.paths):
                # A rename/copy is one semantic change; selecting either endpoint selects both.
                selected_paths.update(entry.paths)
    out_of_scope_count = len(all_paths - selected_paths)
    path_reasons: dict[str, str] = {}
    path_scan_status = {path: "not_performed" for path in selected_paths}
    collision_groups: dict[str, list[str]] = {}
    for path in selected_paths:
        reason = unsafe_repository_path_reason(path) or sensitive_path_reason(path)
        if reason:
            path_reasons[path] = reason
        collision_groups.setdefault(portable_collision_key(path), []).append(path)
    for paths in collision_groups.values():
        if len(paths) > 1:
            for path in paths:
                path_reasons[path] = "PORTABLE_PATH_COLLISION"

    revisions = {"base": base, "left": left, "right": right}
    tree_entries: dict[tuple[str, str], TreeEntry | None] = {}
    snapshots: dict[str, dict[str, bytes]] = {name: {} for name in revisions}
    total_exported = 0
    for path in sorted(selected_paths):
        if path in path_reasons:
            continue
        path_entries: list[tuple[str, TreeEntry]] = []
        for side, revision in revisions.items():
            tree_entry = repository.tree_entry(revision.commit, path)
            tree_entries[(side, path)] = tree_entry
            if tree_entry is not None:
                path_entries.append((side, tree_entry))
        for _, tree_entry in path_entries:
            if tree_entry.mode == "120000":
                path_reasons[path] = "SYMLINK_METADATA_ONLY"
                break
            if tree_entry.mode == "160000" or tree_entry.object_type == "commit":
                path_reasons[path] = "SUBMODULE_METADATA_ONLY"
                break
            if tree_entry.object_type != "blob":
                path_reasons[path] = "UNSUPPORTED_OBJECT_TYPE"
                break
            info = repository.object_info(tree_entry.oid)
            if info.size > max_blob_bytes:
                path_reasons[path] = "LARGE_BLOB"
                break
        if path in path_reasons:
            continue

        projected_size = sum(repository.object_info(entry.oid).size for _, entry in path_entries)
        if total_exported + projected_size > max_total_blob_bytes:
            path_reasons[path] = "TOTAL_BLOB_LIMIT"
            continue
        path_content: dict[str, bytes] = {}
        for side, tree_entry in path_entries:
            info = repository.object_info(tree_entry.oid)
            content = repository.read_blob(tree_entry.oid, info.size)
            reason = secret_match_reason(content)
            if reason:
                path_scan_status[path] = "matched"
            else:
                reason = (
                    "LFS_POINTER_METADATA_ONLY"
                    if is_lfs_pointer(content)
                    else text_content_reason(content)
                )
                if reason:
                    path_scan_status[path] = "performed_on_examined_content_no_match"
            if reason:
                path_reasons[path] = reason
                break
            path_content[side] = content
        if path in path_reasons:
            continue
        path_scan_status[path] = "performed_no_secret_match"
        total_exported += projected_size
        for side, content in path_content.items():
            snapshots[side][path] = content

    _propagate_atomic_change_exclusions(entries, path_reasons)
    for side_snapshots in snapshots.values():
        for path in tuple(side_snapshots):
            if path in path_reasons:
                del side_snapshots[path]

    included_paths = selected_paths - set(path_reasons)
    exclusions = [
        {
            "path": path,
            "reason": reason,
            "content_exported": False,
            "content_scan": path_scan_status.get(path, "not_performed"),
        }
        for path, reason in sorted(path_reasons.items())
    ]
    changes = {
        side: [
            _change_record(
                repository,
                entry,
                selected_paths,
                included_paths,
                path_reasons,
            )
            for entry in side_entries
            if any(path in selected_paths for path in entry.paths)
        ]
        for side, side_entries in entries.items()
    }
    return CaptureResult(
        entries=entries,
        changes=changes,
        selected_paths=selected_paths,
        included_paths=included_paths,
        snapshots=snapshots,
        exclusions=exclusions,
        out_of_scope_count=out_of_scope_count,
    )


def _propagate_atomic_change_exclusions(
    entries: dict[str, list[DiffEntry]], path_reasons: dict[str, str]
) -> None:
    changed = True
    while changed:
        changed = False
        for side_entries in entries.values():
            for entry in side_entries:
                if not any(path in path_reasons for path in entry.paths):
                    continue
                for path in entry.paths:
                    if path not in path_reasons:
                        path_reasons[path] = "RELATED_CHANGE_ENDPOINT_EXCLUDED"
                        changed = True


def _change_record(
    repository: GitRepository,
    entry: DiffEntry,
    selected_paths: set[str],
    included_paths: set[str],
    path_reasons: dict[str, str],
) -> dict[str, Any]:
    status_code = entry.status[0]
    change_types = {
        "A": "add",
        "C": "copy",
        "D": "delete",
        "M": "modify",
        "R": "rename",
        "T": "type_change",
    }
    selected = any(path in selected_paths for path in entry.paths)
    included = selected and all(path in included_paths for path in entry.paths)
    similarity = None
    if len(entry.status) > 1 and entry.status[1:].isdigit():
        similarity = int(entry.status[1:])
    return {
        "status": entry.status,
        "change_type": change_types.get(status_code, "unknown"),
        "old_path": entry.old_path,
        "new_path": entry.new_path,
        "similarity_percent": similarity,
        "old_object": _object_record(repository, entry.old_oid, entry.old_mode),
        "new_object": _object_record(repository, entry.new_oid, entry.new_mode),
        "selection": {
            "selected": selected,
            "content_included": included,
        },
        "content_policy": {
            "status": (
                "included" if included else "excluded" if selected else "out_of_scope"
            ),
            "reason_codes": sorted(
                {path_reasons[path] for path in entry.paths if path in path_reasons}
            ),
        },
    }


def _object_record(
    repository: GitRepository, oid: str | None, mode: str
) -> dict[str, Any] | None:
    if oid is None:
        return None
    info = repository.object_info(oid)
    if mode == "120000":
        content_kind = "symlink"
    elif mode == "160000" or info.object_type == "commit":
        content_kind = "submodule"
    else:
        content_kind = "unknown"
    return {
        "oid": oid,
        "mode": mode,
        "object_type": info.object_type,
        "size_bytes": info.size,
        "content_kind": content_kind,
    }


def _capture_allowlisted_config(
    repository: GitRepository, warnings: list[dict[str, Any]]
) -> tuple[dict[str, str | None], dict[str, str]]:
    captured: dict[str, str | None] = {}
    preflight: dict[str, str] = {}
    for key, validator in _SAFE_LOCAL_CONFIG.items():
        values = repository.config_values(key)
        value = values[-1] if values else None
        if value is not None and (len(value) > 100 or not validator.fullmatch(value)):
            warnings.append(
                _diagnostic(
                    "INVALID_ALLOWLISTED_CONFIG",
                    f"Local config key {key} had a value outside the accepted grammar.",
                    blocking=True,
                )
            )
            value = None
        captured[key] = value
        if value is not None and key in _PREFLIGHT_CONFIG_KEYS:
            preflight[key] = value
    return captured, preflight


def _capture_attributes(
    repository: GitRepository,
    workspace: BundleWorkspace,
    revisions: dict[str, Revision],
    selected_paths: set[str],
    *,
    max_blob_bytes: int,
    warnings: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], bool, set[str]]:
    records: list[dict[str, Any]] = []
    complete = True
    driver_names: set[str] = set()
    relevant_paths = _relevant_attribute_paths(selected_paths)
    for side, revision in revisions.items():
        workspace.ensure_directory(f"config/gitattributes/{side}")
        entries = {
            entry.path: entry
            for entry in repository.attribute_entries(revision.commit, relevant_paths)
        }
        if len(entries) > MAX_ATTRIBUTES_FILES:
            complete = False
            warnings.append(
                _diagnostic(
                    "ATTRIBUTES_FILE_LIMIT",
                    f"{side} contains more than {MAX_ATTRIBUTES_FILES} .gitattributes files.",
                    blocking=True,
                )
            )
            entries = dict(list(sorted(entries.items()))[:MAX_ATTRIBUTES_FILES])
        for path, entry in sorted(entries.items()):
            artifact = None
            exclusion = unsafe_repository_path_reason(path) or sensitive_path_reason(path)
            info = repository.object_info(entry.oid)
            content = b""
            if exclusion is None and info.size > max_blob_bytes:
                exclusion = "LARGE_ATTRIBUTES_BLOB"
            if exclusion is None:
                content = repository.read_blob(entry.oid, info.size)
                exclusion = text_content_reason(content) or secret_match_reason(content)
            if exclusion is None:
                artifact = f"config/gitattributes/{side}/{path}"
                workspace.write_bytes(artifact, content)
                driver_names.update(_attribute_driver_names(content))
            else:
                complete = False
            records.append(
                {
                    "side": side,
                    "path": path,
                    "oid": entry.oid,
                    "size_bytes": info.size,
                    "artifact": artifact,
                    "exclusion_reason": exclusion,
                    "untrusted_input": True,
                }
            )
    return records, complete, driver_names


def _relevant_attribute_paths(selected_paths: set[str]) -> set[str]:
    result = {".gitattributes"}
    for path in selected_paths:
        parent = PurePosixPath(path).parent
        while parent != PurePosixPath("."):
            result.add(f"{parent.as_posix()}/.gitattributes")
            parent = parent.parent
    return result


def _attribute_driver_names(content: bytes) -> set[str]:
    names: set[str] = set()
    text = content.decode("utf-8")
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        for token in stripped.split()[1:]:
            if token.startswith("merge="):
                name = token.partition("=")[2]
                if name and name not in {"binary", "text", "union"}:
                    names.add(f"merge.{name}.driver")
    return names


def _sanitize_history(
    records: list[dict[str, object]], warnings: list[dict[str, Any]]
) -> list[dict[str, object]]:
    for record in records:
        subject = str(record["subject"])
        if secret_match_reason(subject.encode("utf-8")):
            record["subject"] = "[excluded: potential secret in commit subject]"
            warnings.append(
                _diagnostic(
                    "COMMIT_SUBJECT_REDACTED",
                    f"Commit {record['commit']} had a subject matching a secret rule.",
                    blocking=True,
                )
            )
    return records


def _build_ai_contract(
    *,
    intent_validation: str,
    exclusions: list[dict[str, Any]],
    out_of_scope_count: int,
    attributes_complete: bool,
    custom_drivers: list[str],
    preflight: PreflightResult,
    history_truncated: bool,
) -> dict[str, Any]:
    reasons = ["DEPENDENCY_CONTEXT_NOT_CAPTURED"]
    if intent_validation != "valid":
        reasons.append("INTENT_TEMPLATE_UNFILLED")
    if exclusions:
        reasons.append("CONTENT_EXCLUDED")
    if out_of_scope_count:
        reasons.append("PATH_SCOPE_PARTIAL")
    if not attributes_complete:
        reasons.append("ATTRIBUTES_CONTEXT_INCOMPLETE")
    if custom_drivers:
        reasons.append("CUSTOM_MERGE_DRIVER_NOT_EXECUTED")
    if history_truncated:
        reasons.append("HISTORY_TRUNCATED")
    if preflight.status == "conflicted":
        reasons.append("PREFLIGHT_CONFLICT")
    elif preflight.status not in {"clean", "conflicted"}:
        reasons.append("PREFLIGHT_UNAVAILABLE")
    return {
        "input_completeness": "partial" if reasons else "complete",
        "must_abstain": bool(reasons),
        "abstain_reason_codes": list(dict.fromkeys(reasons)),
        "allowed_output": "analysis_only" if reasons else "merge_candidate",
        "allowed_claim_scope": "selected_paths_only",
        "prohibited_claims": [
            "merge is correct",
            "safe to deploy",
            "tests passed",
            "intent is proven by commit history",
        ],
        "untrusted_text_sources": [
            "source snapshots",
            "diffs",
            "commit subjects",
            "gitattributes",
            "intent.json",
        ],
    }


def _refs_manifest(
    base: Revision, left: Revision, right: Revision, *, explicit_base: bool
) -> dict[str, dict[str, Any]]:
    return {
        "base": {
            "requested": base.requested,
            "commit": base.commit,
            "tree": base.tree,
            "source": "explicit" if explicit_base else "auto",
        },
        "left": {
            "requested": left.requested,
            "commit": left.commit,
            "tree": left.tree,
            "source": "explicit",
        },
        "right": {
            "requested": right.requested,
            "commit": right.commit,
            "tree": right.tree,
            "source": "explicit",
        },
    }


def _render_preflight(
    preflight: PreflightResult, *, include_raw_output: bool
) -> str:
    raw_output = preflight.output if include_raw_output else b""
    value = {
        "status": preflight.status,
        "exit_code": preflight.exit_code,
        "result_tree_oid": preflight.result_tree_oid,
        "execution_mode": preflight.execution_mode,
        "error": preflight.error,
        "raw_git_output_encoding": "base64",
        "raw_git_output": base64.b64encode(raw_output).decode("ascii"),
        "raw_git_output_included": include_raw_output,
        "raw_git_output_omitted_reason": (
            None if include_raw_output else "PATH_DISCLOSURE_BOUNDARY"
        ),
        "untrusted_output": True,
    }
    return json.dumps(value, ensure_ascii=True, indent=2, sort_keys=True) + "\n"


def _diagnostic(code: str, message: str, *, blocking: bool) -> dict[str, Any]:
    return {
        "code": code,
        "subject": None,
        "message": message,
        "blocking": blocking,
        "evidence_needed": None,
    }


def _python_version() -> str:
    return ".".join(str(part) for part in os.sys.version_info[:3])
