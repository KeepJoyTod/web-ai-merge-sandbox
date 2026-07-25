from __future__ import annotations

import re
from pathlib import PurePosixPath
import unicodedata

from .errors import BundleError


_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}
_WINDOWS_INVALID_CHARS = set('<>:"\\|?*')
_SENSITIVE_NAMES = {
    ".npmrc",
    ".pypirc",
    ".netrc",
    "credentials",
    "credentials.json",
    "id_dsa",
    "id_ed25519",
    "id_rsa",
    "secrets.json",
}
_SENSITIVE_SUFFIXES = (
    ".jks",
    ".key",
    ".keystore",
    ".p12",
    ".pfx",
    ".pem",
)
_SECRET_PATTERNS = (
    re.compile(br"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    re.compile(br"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(br"\bgh[opusr]_[A-Za-z0-9_]{20,}\b"),
    re.compile(
        br"(?i)\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|passwd|secret)"
        br"\s*[:=]\s*['\"]?[^\s'\"]{8,}"
    ),
    re.compile(br"(?i)\b[a-z][a-z0-9+.-]*://[^\s/:]+:[^\s/@]+@"),
)


def validate_selector(selector: str) -> str:
    reason = unsafe_repository_path_reason(selector)
    if reason:
        raise BundleError(f"Unsafe --path selector '{selector}': {reason}")
    return selector.rstrip("/")


def selector_matches(path: str, selectors: tuple[str, ...]) -> bool:
    if not selectors:
        return True
    return any(path == item or path.startswith(item + "/") for item in selectors)


def unsafe_repository_path_reason(path: str) -> str | None:
    if not path:
        return "empty path"
    if path in {".", ".."} or "//" in path:
        return "path traversal component"
    if path.startswith(("/", "\\")):
        return "absolute path"
    if len(path) >= 2 and path[1] == ":":
        return "drive-qualified path"
    if "\\" in path:
        return "backslash is not portable"
    if any(ord(character) < 32 or ord(character) == 127 for character in path):
        return "control character"
    if any(0xD800 <= ord(character) <= 0xDFFF for character in path):
        return "invalid UTF-8 path"

    parts = PurePosixPath(path).parts
    if any(part in {"", ".", ".."} for part in parts):
        return "path traversal component"
    for part in parts:
        if part.endswith((" ", ".")):
            return "Windows trailing dot or space"
        if any(character in _WINDOWS_INVALID_CHARS for character in part):
            return "Windows-invalid character"
        stem = part.split(".", 1)[0].upper()
        if stem in _WINDOWS_RESERVED_NAMES:
            return "Windows reserved device name"
    return None


def portable_collision_key(path: str) -> str:
    return unicodedata.normalize("NFC", path).casefold()


def sensitive_path_reason(path: str) -> str | None:
    name = PurePosixPath(path).name.casefold()
    if name == ".env" or name.startswith(".env."):
        return "SENSITIVE_PATH_RULE_MATCH"
    if name in _SENSITIVE_NAMES or name.endswith(_SENSITIVE_SUFFIXES):
        return "SENSITIVE_PATH_RULE_MATCH"
    return None


def secret_match_reason(content: bytes) -> str | None:
    for pattern in _SECRET_PATTERNS:
        if pattern.search(content):
            return "POTENTIAL_SECRET_CONTENT"
    return None


def text_content_reason(content: bytes) -> str | None:
    if b"\x00" in content:
        return "BINARY_CONTENT"
    try:
        content.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return "NON_UTF8_CONTENT"
    return None


def is_lfs_pointer(content: bytes) -> bool:
    return content.startswith(b"version https://git-lfs.github.com/spec/v1\n")
