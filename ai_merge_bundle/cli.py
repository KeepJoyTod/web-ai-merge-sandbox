from __future__ import annotations

import argparse
from pathlib import Path
import sys

from .builder import (
    DEFAULT_HISTORY_LIMIT,
    DEFAULT_MAX_BLOB_BYTES,
    DEFAULT_MAX_FILES,
    DEFAULT_MAX_TOTAL_BLOB_BYTES,
    BuildOptions,
    build_bundle,
)
from .errors import BundleError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-merge-bundle",
        description=(
            "Export fixed base/left/right Git evidence, intent, configuration, and an "
            "isolated merge preflight for AI-assisted merge analysis."
        ),
    )
    parser.add_argument("--repo", required=True, type=Path, help="source Git repository")
    parser.add_argument("--left", required=True, help="left branch/ref or full commit OID")
    parser.add_argument("--right", required=True, help="right branch/ref or full commit OID")
    parser.add_argument(
        "--base",
        help="assert the unique best merge-base ref/OID; older or ambiguous bases fail",
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="new output directory; it must not already exist",
    )
    parser.add_argument(
        "--path",
        dest="paths",
        action="append",
        default=[],
        help="literal repository path or directory prefix; repeat to select more",
    )
    parser.add_argument(
        "--intent-file",
        type=Path,
        help="validated intent JSON; otherwise an unfilled template is generated",
    )
    parser.add_argument(
        "-X",
        "--strategy-option",
        dest="strategy_options",
        action="append",
        default=[],
        help="Git ort strategy option; repeat to provide more",
    )
    parser.add_argument("--max-files", type=int, default=DEFAULT_MAX_FILES)
    parser.add_argument("--max-blob-bytes", type=int, default=DEFAULT_MAX_BLOB_BYTES)
    parser.add_argument(
        "--max-total-blob-bytes",
        type=int,
        default=DEFAULT_MAX_TOTAL_BLOB_BYTES,
    )
    parser.add_argument("--history-limit", type=int, default=DEFAULT_HISTORY_LIMIT)
    return parser


def main(arguments: list[str] | None = None) -> int:
    parser = build_parser()
    namespace = parser.parse_args(arguments)
    try:
        output = build_bundle(
            BuildOptions(
                repo=namespace.repo,
                left=namespace.left,
                right=namespace.right,
                base=namespace.base,
                output=namespace.output,
                paths=tuple(namespace.paths),
                intent_file=namespace.intent_file,
                strategy_options=tuple(namespace.strategy_options),
                max_files=namespace.max_files,
                max_blob_bytes=namespace.max_blob_bytes,
                max_total_blob_bytes=namespace.max_total_blob_bytes,
                history_limit=namespace.history_limit,
            )
        )
    except BundleError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Bundle created: {output}")
    return 0
