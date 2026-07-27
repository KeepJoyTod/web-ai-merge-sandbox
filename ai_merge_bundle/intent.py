from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .errors import BundleError
from .policy import secret_match_reason


MAX_INTENT_BYTES = 64 * 1024
_SIDE_KEYS = {"goal", "must_preserve", "must_change", "evidence", "unknowns"}
_TOP_LEVEL_KEYS = {
    "left",
    "right",
    "combined_invariants",
    "acceptance_checks",
    "known_risks",
    "out_of_scope",
}


def intent_template() -> dict[str, Any]:
    side = {
        "goal": None,
        "must_preserve": [],
        "must_change": [],
        "evidence": [],
        "unknowns": [],
    }
    return {
        "left": dict(side),
        "right": dict(side),
        "combined_invariants": [],
        "acceptance_checks": [],
        "known_risks": [],
        "out_of_scope": [],
    }


def load_intent(path: Path | None) -> tuple[dict[str, Any], str]:
    if path is None:
        return intent_template(), "template_unfilled"

    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise BundleError(f"Cannot read intent file: {exc}") from exc
    if len(raw) > MAX_INTENT_BYTES:
        raise BundleError(f"Intent JSON exceeds {MAX_INTENT_BYTES} bytes")
    secret_reason = secret_match_reason(raw)
    if secret_reason:
        raise BundleError(f"Intent JSON rejected: {secret_reason}")

    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError, BundleError) as exc:
        raise BundleError(f"Invalid intent JSON: {exc}") from exc
    _validate_intent(value)
    normalized = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    normalized_secret_reason = secret_match_reason(normalized)
    if normalized_secret_reason:
        raise BundleError(
            f"Intent JSON rejected after Unicode normalization: {normalized_secret_reason}"
        )
    return value, "valid"


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise BundleError(f"duplicate JSON key '{key}'")
        result[key] = value
    return result


def _validate_intent(value: Any) -> None:
    if not isinstance(value, dict):
        raise BundleError("intent root must be an object")
    unknown = set(value) - _TOP_LEVEL_KEYS
    if unknown:
        raise BundleError(f"unknown intent fields: {', '.join(sorted(unknown))}")
    for required in ("left", "right", "combined_invariants"):
        if required not in value:
            raise BundleError(f"intent field '{required}' is required")

    for side_name in ("left", "right"):
        side = value[side_name]
        if not isinstance(side, dict):
            raise BundleError(f"intent.{side_name} must be an object")
        side_unknown = set(side) - _SIDE_KEYS
        if side_unknown:
            raise BundleError(
                f"unknown intent.{side_name} fields: {', '.join(sorted(side_unknown))}"
            )
        goal = side.get("goal")
        if not isinstance(goal, str) or not goal.strip():
            raise BundleError(f"intent.{side_name}.goal must be a non-empty string")
        if len(goal) > 2_000:
            raise BundleError(f"intent.{side_name}.goal is too long")
        for field in _SIDE_KEYS - {"goal"}:
            _validate_string_list(side.get(field, []), f"intent.{side_name}.{field}")

    for field in _TOP_LEVEL_KEYS - {"left", "right"}:
        _validate_string_list(value.get(field, []), f"intent.{field}")


def _validate_string_list(value: Any, field: str) -> None:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise BundleError(f"{field} must be an array of strings")
    if len(value) > 100 or any(len(item) > 2_000 for item in value):
        raise BundleError(f"{field} exceeds its size limit")
