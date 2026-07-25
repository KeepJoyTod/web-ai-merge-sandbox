"""Fail-closed contract tests for the internal model gateway configuration.

The fixture intentionally contains only reference-shaped certificate/key values.
It must remain independent of a running gateway, real credentials, or network.
"""

from __future__ import annotations

from copy import deepcopy
import re
import unittest

from ai_merge_platform.model.contracts import (
    GatewayConfigError,
    ModelGatewayConfig,
    load_model_gateway_config,
)


ENDPOINT = "https://model-gateway.internal.example/v1/chat/completions"


def valid_config() -> dict[str, object]:
    """Return an independently mutable, non-secret gateway configuration."""

    return {
        "schema_version": "v1",
        "endpoint": ENDPOINT,
        "endpoint_allowlist": [ENDPOINT],
        "tls_mode": "mtls",
        "service_identity": (
            "spiffe://cluster.internal/ns/ai-merge/sa/proposal-worker"
        ),
        "client_certificate_ref": "secret-ref://ai-merge/model-gateway#tls.crt",
        "client_key_ref": "secret-ref://ai-merge/model-gateway#tls.key",
        "request_schema": "openai-chat-completions-v1",
        "model_id": "internal-merge-assistant",
        "model_version": "1.4.2",
        "connect_timeout_seconds": 3,
        "request_timeout_seconds": 30,
        "max_request_bytes": 65_536,
        "max_response_bytes": 65_536,
        "retention": {
            "request_retention": "zero",
            "response_retention": "zero",
            "raw_prompt_logging": False,
            "raw_response_logging": False,
            "audit_metadata_fields": ["event_type", "candidate_digest"],
        },
    }


def valid_toml() -> str:
    return """\
[model_gateway]
schema_version = "v1"
endpoint = "https://model-gateway.internal.example/v1/chat/completions"
endpoint_allowlist = ["https://model-gateway.internal.example/v1/chat/completions"]
tls_mode = "mtls"
service_identity = "spiffe://cluster.internal/ns/ai-merge/sa/proposal-worker"
client_certificate_ref = "secret-ref://ai-merge/model-gateway#tls.crt"
client_key_ref = "secret-ref://ai-merge/model-gateway#tls.key"
request_schema = "openai-chat-completions-v1"
model_id = "internal-merge-assistant"
model_version = "1.4.2"
connect_timeout_seconds = 3
request_timeout_seconds = 30
max_request_bytes = 65536
max_response_bytes = 65536

[model_gateway.retention]
request_retention = "zero"
response_retention = "zero"
raw_prompt_logging = false
raw_response_logging = false
audit_metadata_fields = ["event_type", "candidate_digest"]
"""


class ModelGatewayConfigTests(unittest.TestCase):
    def test_valid_mtls_config_has_stable_sha256_fingerprint(self) -> None:
        first = ModelGatewayConfig.from_dict(valid_config())
        second = ModelGatewayConfig.from_dict(valid_config())

        self.assertEqual(first.schema_version, "v1")
        self.assertEqual(first.endpoint, ENDPOINT)
        self.assertEqual(first.tls_mode, "mtls")
        self.assertEqual(first.request_schema, "openai-chat-completions-v1")
        self.assertEqual(first.fingerprint, second.fingerprint)
        self.assertRegex(first.fingerprint, re.compile(r"^[0-9a-f]{64}$"))

    def test_endpoint_must_be_https_canonical_and_explicitly_allowlisted(self) -> None:
        cases = {
            "not_allowlisted": {
                "endpoint": "https://other.internal.example/v1/chat/completions"
            },
            "plain_http": {
                "endpoint": "http://model-gateway.internal.example/v1/chat/completions"
            },
            "explicit_port": {
                "endpoint": "https://model-gateway.internal.example:443/v1/chat/completions"
            },
            "query": {"endpoint": ENDPOINT + "?debug=true"},
            "userinfo": {
                "endpoint": "https://operator@model-gateway.internal.example/v1/chat/completions"
            },
        }

        for name, updates in cases.items():
            with self.subTest(name=name):
                config = valid_config()
                config.update(updates)

                with self.assertRaises(GatewayConfigError):
                    ModelGatewayConfig.from_dict(config)

    def test_mtls_identity_and_credential_references_are_mandatory_and_non_secret(self) -> None:
        cases: dict[str, object] = {
            "tls_mode": "tls",
            "service_identity": "proposal-worker",
            "certificate_inline_pem": "-----BEGIN CERTIFICATE-----\nvalue",
            "key_inline_pem": "-----BEGIN PRIVATE KEY-----\nvalue",
        }

        for name, value in cases.items():
            with self.subTest(name=name):
                config = valid_config()
                if name == "tls_mode":
                    config["tls_mode"] = value
                elif name == "service_identity":
                    config["service_identity"] = value
                elif name == "certificate_inline_pem":
                    config["client_certificate_ref"] = value
                else:
                    config["client_key_ref"] = value

                with self.assertRaises(GatewayConfigError):
                    ModelGatewayConfig.from_dict(config)

    def test_unknown_or_token_like_fields_are_rejected_at_every_level(self) -> None:
        for field, value in {
            "api_key": "not-a-real-secret",
            "token": "not-a-real-token",
            "authorization": "Bearer not-a-real-token",
        }.items():
            with self.subTest(field=field):
                config = valid_config()
                config[field] = value

                with self.assertRaises(GatewayConfigError):
                    ModelGatewayConfig.from_dict(config)

        config = valid_config()
        retention = deepcopy(config["retention"])
        assert isinstance(retention, dict)
        retention["api_key"] = "not-a-real-secret"
        config["retention"] = retention

        with self.assertRaises(GatewayConfigError):
            ModelGatewayConfig.from_dict(config)

    def test_model_version_timeouts_and_budgets_fail_closed_when_out_of_bounds(self) -> None:
        cases: dict[str, object] = {
            "latest_version": "latest",
            "malformed_version": "version with spaces",
            "zero_connect_timeout": 0,
            "request_shorter_than_connect": 2,
            "zero_request_budget": 0,
            "oversized_response_budget": 100_000_000,
        }

        for name, value in cases.items():
            with self.subTest(name=name):
                config = valid_config()
                if name.endswith("version"):
                    config["model_version"] = value
                elif name == "zero_connect_timeout":
                    config["connect_timeout_seconds"] = value
                elif name == "request_shorter_than_connect":
                    config["request_timeout_seconds"] = value
                elif name == "zero_request_budget":
                    config["max_request_bytes"] = value
                else:
                    config["max_response_bytes"] = value

                with self.assertRaises(GatewayConfigError):
                    ModelGatewayConfig.from_dict(config)

    def test_zero_retention_and_allowlisted_structured_audit_metadata_are_required(self) -> None:
        cases: dict[str, object] = {
            "request_retention": "ninety-days",
            "response_retention": "one-day",
            "raw_prompt_logging": True,
            "raw_response_logging": True,
            "raw_prompt_audit_field": ["model_id", "raw_prompt"],
            "disallowed_audit_field": ["model_id", "raw_prompt"],
        }

        for name, value in cases.items():
            with self.subTest(name=name):
                config = valid_config()
                retention = deepcopy(config["retention"])
                assert isinstance(retention, dict)
                retention[name if name in retention else "audit_metadata_fields"] = value
                config["retention"] = retention

                with self.assertRaises(GatewayConfigError):
                    ModelGatewayConfig.from_dict(config)

    def test_toml_loader_accepts_only_model_gateway_root_and_expected_fingerprint(self) -> None:
        expected = ModelGatewayConfig.from_dict(valid_config()).fingerprint
        loaded = load_model_gateway_config(valid_toml().encode("utf-8"), expected_fingerprint=expected)

        self.assertEqual(loaded.fingerprint, expected)

        invalid_cases = {
            "invalid_toml": "[model_gateway\nendpoint = 'https://example.invalid'",
            "wrong_root": valid_toml().replace("[model_gateway]", "[gateway]", 1),
        }
        for name, raw_toml in invalid_cases.items():
            with self.subTest(name=name):
                with self.assertRaises(GatewayConfigError):
                    load_model_gateway_config(raw_toml, expected_fingerprint=expected)

        for name, fingerprint in {
            "malformed_expected_fingerprint": "not-a-sha256",
            "mismatched_expected_fingerprint": "0" * 64,
        }.items():
            with self.subTest(name=name):
                with self.assertRaises(GatewayConfigError):
                    load_model_gateway_config(valid_toml(), expected_fingerprint=fingerprint)


if __name__ == "__main__":
    unittest.main()
