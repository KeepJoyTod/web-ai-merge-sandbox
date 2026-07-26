"""Pure, fail-closed preflight for future GitHub governance activation.

The module consumes bounded configuration projections only.  It performs no
network, GitHub, credential, filesystem, or subprocess operations and returns
abstract change names rather than GitHub API payloads.
"""

from __future__ import annotations

from dataclasses import dataclass
import re


_IDENTITY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,254}$")
_GATE_ROLES = frozenset(
    {"production-gate", "shadow-advisory", "final-sha-static-advisory"}
)


@dataclass(frozen=True)
class ObservedRequiredGate:
    workflow_id: object
    check_context: object
    integration_id: object
    gate_role: object
    covers_pull_request: object
    covers_merge_group: object


@dataclass(frozen=True)
class GovernanceActivationProjection:
    repository_identity: object
    branch: object
    owner_approved: object
    owner_approval_reference: object
    required_workflow_id: object
    required_check_context: object
    required_check_integration_id: object
    required_code_owner_reviews: object
    dismiss_stale_reviews: object
    require_last_push_approval: object
    bypass_actor_ids: object
    allow_force_push: object
    allow_deletion: object
    merge_queue_enabled: object
    require_final_sha_revalidation: object


@dataclass(frozen=True)
class ObservedGovernanceInventory:
    repository_identity: object
    default_branch: object
    ruleset_feature_available: object
    merge_queue_feature_available: object
    required_gates: object
    code_owner_actor_ids: object


@dataclass(frozen=True)
class GovernancePreflightRequest:
    desired: object
    observed: object
    expected_repository_identity: object
    expected_branch: object


@dataclass(frozen=True)
class GovernancePreflightDecision:
    status: str
    reason_code: str | None
    repository_identity: str | None
    branch: str | None
    change_batch: tuple[str, ...]


def evaluate_governance_activation_preflight(
    request: object,
) -> GovernancePreflightDecision:
    try:
        if not isinstance(request, GovernancePreflightRequest):
            return _abstain("INVALID_GOVERNANCE_REQUEST")
        if not isinstance(request.desired, GovernanceActivationProjection):
            return _abstain("INVALID_GOVERNANCE_REQUEST")
        if not isinstance(request.observed, ObservedGovernanceInventory):
            return _abstain("INVALID_GOVERNANCE_REQUEST")
        expected_repository = _identity(request.expected_repository_identity)
        expected_branch = _branch(request.expected_branch)
        desired = request.desired
        observed = request.observed
        if (
            _identity(desired.repository_identity) != expected_repository
            or _identity(observed.repository_identity) != expected_repository
        ):
            return _abstain("REPOSITORY_MISMATCH")
        if (
            _branch(desired.branch) != expected_branch
            or _branch(observed.default_branch) != expected_branch
        ):
            return _abstain("BRANCH_MISMATCH")
        if desired.owner_approved is not True:
            return _abstain("OWNER_APPROVAL_REQUIRED")
        if not _is_bounded_text(desired.owner_approval_reference, 256):
            return _abstain("OWNER_APPROVAL_REQUIRED")
        if not _is_positive_int(desired.required_workflow_id):
            return _abstain("REQUIRED_WORKFLOW_UNRESOLVED")
        if not _is_bounded_text(desired.required_check_context, 256):
            return _abstain("REQUIRED_CHECK_CONTEXT_UNRESOLVED")
        if not _is_positive_int(desired.required_check_integration_id):
            return _abstain("REQUIRED_CHECK_INTEGRATION_UNRESOLVED")
        gates = _required_gates(observed.required_gates)
        for candidate in gates:
            if (
                candidate.workflow_id == desired.required_workflow_id
                and candidate.check_context == desired.required_check_context
                and candidate.integration_id == desired.required_check_integration_id
                and candidate.gate_role != "production-gate"
            ):
                return _abstain("ADVISORY_CHECK_REQUIRED")
        production_gates = tuple(
            gate for gate in gates if gate.gate_role == "production-gate"
        )
        if len(production_gates) != 1:
            return _abstain("REQUIRED_GATE_NOT_UNIQUE")
        gate = production_gates[0]
        if (
            gate.workflow_id != desired.required_workflow_id
            or gate.check_context != desired.required_check_context
            or gate.integration_id != desired.required_check_integration_id
        ):
            return _abstain("REQUIRED_GATE_BINDING_MISMATCH")
        if gate.covers_pull_request is not True or gate.covers_merge_group is not True:
            return _abstain("REQUIRED_GATE_EVENT_COVERAGE_INCOMPLETE")
        if not _is_positive_int(desired.required_code_owner_reviews):
            return _abstain("INDEPENDENT_CODE_OWNER_REQUIRED")
        code_owner_ids = _actor_ids(observed.code_owner_actor_ids)
        if len(set(code_owner_ids)) <= desired.required_code_owner_reviews:
            return _abstain("INDEPENDENT_CODE_OWNER_REQUIRED")
        if desired.dismiss_stale_reviews is not True:
            return _abstain("STALE_REVIEW_DISMISSAL_REQUIRED")
        if desired.require_last_push_approval is not True:
            return _abstain("LAST_PUSH_APPROVAL_REQUIRED")
        if _actor_ids(desired.bypass_actor_ids):
            return _abstain("BYPASS_ACTORS_PRESENT")
        if desired.allow_force_push is not False:
            return _abstain("FORCE_PUSH_ALLOWED")
        if desired.allow_deletion is not False:
            return _abstain("DELETION_ALLOWED")
        if observed.ruleset_feature_available is not True:
            return _abstain("RULESET_FEATURE_UNAVAILABLE")
        if observed.merge_queue_feature_available is not True:
            return _abstain("MERGE_QUEUE_FEATURE_UNAVAILABLE")
        if desired.merge_queue_enabled is not True:
            return _abstain("MERGE_QUEUE_NOT_ENABLED")
        if desired.require_final_sha_revalidation is not True:
            return _abstain("FINAL_SHA_REVALIDATION_REQUIRED")
        return GovernancePreflightDecision(
            status="ready-for-evaluate",
            reason_code=None,
            repository_identity=expected_repository,
            branch=expected_branch,
            change_batch=(
                "bind-required-production-gate",
                "upsert-main-ruleset-evaluate",
                "validate-merge-queue-final-sha",
            ),
        )
    except (AttributeError, TypeError, ValueError, UnicodeError):
        return _abstain("INVALID_GOVERNANCE_REQUEST")


def _identity(value: object) -> str:
    if not isinstance(value, str) or _IDENTITY_RE.fullmatch(value) is None:
        raise ValueError("repository identity")
    return value


def _branch(value: object) -> str:
    if (
        not isinstance(value, str)
        or _BRANCH_RE.fullmatch(value) is None
        or ".." in value
    ):
        raise ValueError("branch")
    return value


def _is_bounded_text(value: object, limit: int) -> bool:
    return isinstance(value, str) and bool(value) and len(value.encode("utf-8")) <= limit


def _is_positive_int(value: object) -> bool:
    return type(value) is int and value > 0


def _required_gates(value: object) -> tuple[ObservedRequiredGate, ...]:
    if not isinstance(value, tuple):
        raise ValueError("required gates")
    for gate in value:
        if not isinstance(gate, ObservedRequiredGate):
            raise ValueError("required gate")
        if (
            not _is_positive_int(gate.workflow_id)
            or not _is_bounded_text(gate.check_context, 256)
            or not _is_positive_int(gate.integration_id)
            or gate.gate_role not in _GATE_ROLES
            or type(gate.covers_pull_request) is not bool
            or type(gate.covers_merge_group) is not bool
        ):
            raise ValueError("required gate fields")
    return value


def _actor_ids(value: object) -> tuple[int, ...]:
    if not isinstance(value, tuple) or any(not _is_positive_int(item) for item in value):
        raise ValueError("actor ids")
    return value


def _abstain(reason_code: str) -> GovernancePreflightDecision:
    return GovernancePreflightDecision(
        status="abstain",
        reason_code=reason_code,
        repository_identity=None,
        branch=None,
        change_batch=(),
    )


__all__ = [
    "GovernanceActivationProjection",
    "GovernancePreflightDecision",
    "GovernancePreflightRequest",
    "ObservedGovernanceInventory",
    "ObservedRequiredGate",
    "evaluate_governance_activation_preflight",
]
