"""Local contracts for the fail-closed model proposal boundary.

These objects deliberately carry no provider URL, credential, repository path,
or untrusted prompt text.  Provider selection belongs to trusted orchestration
outside this pure-Python seam.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re
import tomllib
from types import MappingProxyType
from urllib.parse import urlsplit

from ai_merge_platform.contracts import (
    ContractValidationError,
    EvidenceManifest,
    IntentAttestation,
    Revision,
    canonical_json_bytes,
    sha256_hex,
)
from ai_merge_platform.eligibility import CandidateEligibilityDecision


_GATEWAY_SCHEMA_VERSION = "v1"
_REQUEST_SCHEMA = "openai-chat-completions-v1"
_TLS_MODE = "mtls"
_FINGERPRINT_RE = re.compile(r"^[0-9a-f]{64}$")
_SPIFFE_IDENTITY_RE = re.compile(
    r"^spiffe://[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?/ns/[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?/sa/[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"
)
_MODEL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,127}$")
_MODEL_VERSION_RE = re.compile(
    r"^(?:[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?|[0-9a-f]{64})$"
)
_AUDIT_FIELD_ALLOWLIST = frozenset(
    {
        "config_fingerprint",
        "candidate_digest",
        "error_code",
        "event_type",
        "latency_ms",
        "model_id",
        "model_version",
        "request_digest",
        "response_digest",
        "status_code",
    }
)
_MAX_CONNECT_TIMEOUT_SECONDS = 10
_MAX_REQUEST_TIMEOUT_SECONDS = 60
_MAX_REQUEST_BYTES = 262_144
_MAX_RESPONSE_BYTES = 1_048_576
_MAX_CONFIG_BYTES = 65_536


class GatewayConfigError(ContractValidationError):
    """Raised when a model-gateway configuration is unsafe or malformed."""


@dataclass(frozen=True)
class GatewayRetention:
    """Zero-retention audit policy with an explicit metadata-only allowlist."""

    request_retention: str
    response_retention: str
    raw_prompt_logging: bool
    raw_response_logging: bool
    audit_metadata_fields: tuple[str, ...]


@dataclass(frozen=True)
class ModelGatewayConfig:
    """Trusted, secret-free configuration for a future production transport.

    The object deliberately stores certificate *references*, never certificate
    bytes, private keys, bearer tokens, or an authorization header.  A caller
    must compare ``fingerprint`` with a value injected by its trusted control
    plane before constructing an HTTP/mTLS transport.
    """

    schema_version: str
    endpoint: str
    endpoint_allowlist: tuple[str, ...]
    tls_mode: str
    service_identity: str
    client_certificate_ref: str
    client_key_ref: str
    request_schema: str
    model_id: str
    model_version: str
    connect_timeout_seconds: int
    request_timeout_seconds: int
    max_request_bytes: int
    max_response_bytes: int
    retention: GatewayRetention

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> "ModelGatewayConfig":
        data = _gateway_mapping(payload, "model_gateway")
        _require_exact_keys(
            data,
            {
                "schema_version",
                "endpoint",
                "endpoint_allowlist",
                "tls_mode",
                "service_identity",
                "client_certificate_ref",
                "client_key_ref",
                "request_schema",
                "model_id",
                "model_version",
                "connect_timeout_seconds",
                "request_timeout_seconds",
                "max_request_bytes",
                "max_response_bytes",
                "retention",
            },
            "model_gateway",
        )
        endpoint = _endpoint(data["endpoint"], "endpoint")
        endpoint_allowlist = _endpoint_allowlist(data["endpoint_allowlist"])
        if endpoint not in endpoint_allowlist:
            raise GatewayConfigError("endpoint is not included in endpoint_allowlist")
        tls_mode = _nonempty_string(data["tls_mode"], "tls_mode")
        if tls_mode != _TLS_MODE:
            raise GatewayConfigError("tls_mode must be mtls")
        connect_timeout = _bounded_positive_int(
            data["connect_timeout_seconds"],
            "connect_timeout_seconds",
            _MAX_CONNECT_TIMEOUT_SECONDS,
        )
        request_timeout = _bounded_positive_int(
            data["request_timeout_seconds"],
            "request_timeout_seconds",
            _MAX_REQUEST_TIMEOUT_SECONDS,
        )
        if connect_timeout > request_timeout:
            raise GatewayConfigError("connect timeout cannot exceed request timeout")
        return cls(
            schema_version=_gateway_schema_version(data["schema_version"]),
            endpoint=endpoint,
            endpoint_allowlist=endpoint_allowlist,
            tls_mode=tls_mode,
            service_identity=_service_identity(data["service_identity"]),
            client_certificate_ref=_credential_reference(
                data["client_certificate_ref"], "client_certificate_ref"
            ),
            client_key_ref=_credential_reference(data["client_key_ref"], "client_key_ref"),
            request_schema=_request_schema(data["request_schema"]),
            model_id=_model_id(data["model_id"]),
            model_version=_model_version(data["model_version"]),
            connect_timeout_seconds=connect_timeout,
            request_timeout_seconds=request_timeout,
            max_request_bytes=_bounded_positive_int(
                data["max_request_bytes"], "max_request_bytes", _MAX_REQUEST_BYTES
            ),
            max_response_bytes=_bounded_positive_int(
                data["max_response_bytes"], "max_response_bytes", _MAX_RESPONSE_BYTES
            ),
            retention=_retention(data["retention"]),
        )

    def as_dict(self) -> dict[str, object]:
        """Return the canonical, secret-free payload used for fingerprinting."""

        return {
            "schema_version": self.schema_version,
            "endpoint": self.endpoint,
            "endpoint_allowlist": list(self.endpoint_allowlist),
            "tls_mode": self.tls_mode,
            "service_identity": self.service_identity,
            "client_certificate_ref": self.client_certificate_ref,
            "client_key_ref": self.client_key_ref,
            "request_schema": self.request_schema,
            "model_id": self.model_id,
            "model_version": self.model_version,
            "connect_timeout_seconds": self.connect_timeout_seconds,
            "request_timeout_seconds": self.request_timeout_seconds,
            "max_request_bytes": self.max_request_bytes,
            "max_response_bytes": self.max_response_bytes,
            "retention": {
                "request_retention": self.retention.request_retention,
                "response_retention": self.retention.response_retention,
                "raw_prompt_logging": self.retention.raw_prompt_logging,
                "raw_response_logging": self.retention.raw_response_logging,
                "audit_metadata_fields": list(self.retention.audit_metadata_fields),
            },
        }

    @property
    def fingerprint(self) -> str:
        return sha256_hex(canonical_json_bytes(self.as_dict()))


def load_model_gateway_config(
    raw_toml: str | bytes, *, expected_fingerprint: str
) -> ModelGatewayConfig:
    """Load one exact TOML configuration and verify its trusted fingerprint.

    ``expected_fingerprint`` must originate from an independently protected
    deployment/control-plane channel.  The same TOML cannot attest to itself.
    """

    if isinstance(raw_toml, bytes):
        try:
            raw_toml = raw_toml.decode("utf-8", "strict")
        except UnicodeDecodeError as error:
            raise GatewayConfigError("gateway configuration must be UTF-8") from error
    if not isinstance(raw_toml, str) or not raw_toml or "\x00" in raw_toml:
        raise GatewayConfigError("gateway configuration must be non-empty TOML text")
    if len(raw_toml.encode("utf-8")) > _MAX_CONFIG_BYTES:
        raise GatewayConfigError("gateway configuration exceeds the byte budget")
    if not isinstance(expected_fingerprint, str) or not _FINGERPRINT_RE.fullmatch(
        expected_fingerprint
    ):
        raise GatewayConfigError("expected_fingerprint must be a SHA-256 digest")
    try:
        document = tomllib.loads(raw_toml)
    except tomllib.TOMLDecodeError as error:
        raise GatewayConfigError("gateway configuration is not valid TOML") from error
    document = _gateway_mapping(document, "gateway configuration")
    _require_exact_keys(document, {"model_gateway"}, "gateway configuration")
    config = ModelGatewayConfig.from_dict(
        _gateway_mapping(document["model_gateway"], "model_gateway")
    )
    if config.fingerprint != expected_fingerprint:
        raise GatewayConfigError("gateway configuration fingerprint mismatch")
    return config


def _gateway_mapping(value: object, name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise GatewayConfigError(f"{name} must be a string-keyed object")
    return MappingProxyType(dict(value))


def _require_exact_keys(data: Mapping[str, object], expected: set[str], name: str) -> None:
    actual = set(data)
    if actual != expected:
        missing = sorted(expected - actual)
        unexpected = sorted(actual - expected)
        raise GatewayConfigError(
            f"{name} fields mismatch: missing={missing}, unexpected={unexpected}"
        )


def _gateway_schema_version(value: object) -> str:
    if value != _GATEWAY_SCHEMA_VERSION:
        raise GatewayConfigError("unsupported gateway schema_version")
    return value


def _endpoint_allowlist(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or len(value) > 16:
        raise GatewayConfigError("endpoint_allowlist must be a non-empty list")
    endpoints = tuple(_endpoint(item, "endpoint_allowlist item") for item in value)
    if len(set(endpoints)) != len(endpoints):
        raise GatewayConfigError("endpoint_allowlist must not contain duplicates")
    return tuple(sorted(endpoints))


def _endpoint(value: object, name: str) -> str:
    endpoint = _nonempty_string(value, name)
    try:
        parsed = urlsplit(endpoint)
    except ValueError as error:
        raise GatewayConfigError(f"{name} is not a valid URL") from error
    try:
        port = parsed.port
    except ValueError as error:
        raise GatewayConfigError(f"{name} has an invalid port") from error
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
        or parsed.query
        or parsed.fragment
        or parsed.path != "/v1/chat/completions"
    ):
        raise GatewayConfigError(
            f"{name} must be an HTTPS OpenAI chat-completions URL without credentials"
        )
    hostname = parsed.hostname.lower().rstrip(".")
    if not hostname or ":" in hostname or _looks_like_ipv4_address(hostname):
        raise GatewayConfigError(f"{name} must use a DNS hostname, not an IP address")
    return f"https://{hostname}/v1/chat/completions"


def _looks_like_ipv4_address(value: str) -> bool:
    parts = value.split(".")
    return len(parts) == 4 and all(part.isdigit() and 0 <= int(part) <= 255 for part in parts)


def _service_identity(value: object) -> str:
    identity = _nonempty_string(value, "service_identity")
    if len(identity.encode("utf-8")) > 256 or not _SPIFFE_IDENTITY_RE.fullmatch(identity):
        raise GatewayConfigError("service_identity must be a Kubernetes SPIFFE URI")
    return identity


def _credential_reference(value: object, name: str) -> str:
    reference = _nonempty_string(value, name)
    try:
        parsed = urlsplit(reference)
    except ValueError as error:
        raise GatewayConfigError(f"{name} is not a valid credential reference") from error
    if (
        parsed.scheme != "secret-ref"
        or not parsed.netloc
        or not parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or any(char.isspace() for char in reference)
        or "-----BEGIN" in reference
        or len(reference.encode("utf-8")) > 512
    ):
        raise GatewayConfigError(f"{name} must be a secret-ref URI, not secret material")
    return reference


def _request_schema(value: object) -> str:
    schema = _nonempty_string(value, "request_schema")
    if schema != _REQUEST_SCHEMA:
        raise GatewayConfigError("unsupported request_schema")
    return schema


def _model_id(value: object) -> str:
    model_id = _nonempty_string(value, "model_id")
    if not _MODEL_ID_RE.fullmatch(model_id) or model_id.lower() in {"latest", "default"}:
        raise GatewayConfigError("model_id has unsupported characters")
    return model_id


def _model_version(value: object) -> str:
    version = _nonempty_string(value, "model_version")
    if not _MODEL_VERSION_RE.fullmatch(version) or version.lower() == "latest":
        raise GatewayConfigError("model_version must be an immutable revision, not latest")
    return version


def _bounded_positive_int(value: object, name: str, maximum: int) -> int:
    if type(value) is not int or not 0 < value <= maximum:
        raise GatewayConfigError(f"{name} must be an integer in 1..{maximum}")
    return value


def _nonempty_string(value: object, name: str) -> str:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise GatewayConfigError(f"{name} must be a non-empty string")
    return value


def _retention(value: object) -> GatewayRetention:
    data = _gateway_mapping(value, "retention")
    _require_exact_keys(
        data,
        {
            "request_retention",
            "response_retention",
            "raw_prompt_logging",
            "raw_response_logging",
            "audit_metadata_fields",
        },
        "retention",
    )
    if data["request_retention"] != "zero" or data["response_retention"] != "zero":
        raise GatewayConfigError("request and response retention must be zero")
    if data["raw_prompt_logging"] is not False or data["raw_response_logging"] is not False:
        raise GatewayConfigError("raw prompt and response logging must be disabled")
    fields = data["audit_metadata_fields"]
    if not isinstance(fields, list) or not fields or any(
        not isinstance(field, str) for field in fields
    ):
        raise GatewayConfigError("audit_metadata_fields must be a non-empty string list")
    if (
        len(fields) > len(_AUDIT_FIELD_ALLOWLIST)
        or len(set(fields)) != len(fields)
        or not set(fields) <= _AUDIT_FIELD_ALLOWLIST
    ):
        raise GatewayConfigError("audit_metadata_fields contains a disallowed field")
    return GatewayRetention(
        request_retention="zero",
        response_retention="zero",
        raw_prompt_logging=False,
        raw_response_logging=False,
        audit_metadata_fields=tuple(sorted(fields)),
    )


@dataclass(frozen=True)
class ProposalContext:
    """All trusted facts which a proposal must bind before a transport call.

    Validation is intentionally performed by :func:`model.service.propose` so
    callers can construct fixtures representing malformed or stale inputs and
    observe a deterministic local abstention.
    """

    base: Revision
    left: Revision
    right: Revision
    evidence_manifest: EvidenceManifest
    intent_attestation: IntentAttestation
    evidence_artifact_manifest: Mapping[str, object]
    evidence_manifest_digest: str
    trusted_evidence_manifest_digest: str
    evidence_artifact_digest: str
    trusted_evidence_artifact_digest: str
    evidence_producer_id: str
    trusted_evidence_producer_id: str
    evidence_run_id: str
    trusted_evidence_run_id: str
    trusted_approval_source: str
    trusted_left_owner_id: str
    trusted_right_owner_id: str
    trusted_left_owner_attested_at: str
    trusted_right_owner_attested_at: str
    intent_digest: str
    policy_digest: str
    eligibility: CandidateEligibilityDecision
    path_closure: tuple[str, ...]
    prompt_digest: str
    provider_config_fingerprint: str
    unresolved_unknowns: tuple[str, ...]
    max_model_response_bytes: int


__all__ = [
    "GatewayConfigError",
    "GatewayRetention",
    "ModelGatewayConfig",
    "ProposalContext",
    "load_model_gateway_config",
]
