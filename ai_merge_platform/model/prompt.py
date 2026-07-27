"""Deterministic prompt construction for the local fake-model seam."""

from __future__ import annotations

from ai_merge_platform.contracts import canonical_json_bytes

from .contracts import ProposalContext


def build_prompt(context: ProposalContext) -> str:
    """Build a fixed, metadata-only request from the bound proposal context.

    The current local checkpoint intentionally does not include repository
    content.  That prevents this layer from accidentally treating source or
    artifact text as instructions before an evidence-to-prompt data contract is
    separately approved.
    """

    payload = {
        "contract": "ai-merge-proposal-v1",
        "revisions": {
            "base": {"commit": context.base.commit, "tree": context.base.tree},
            "left": {"commit": context.left.commit, "tree": context.left.tree},
            "right": {"commit": context.right.commit, "tree": context.right.tree},
        },
        "evidence_manifest_digest": context.evidence_manifest_digest,
        "evidence_artifact_digest": context.evidence_artifact_digest,
        "evidence_producer": {
            "id": context.evidence_producer_id,
            "run_id": context.evidence_run_id,
        },
        "intent_digest": context.intent_digest,
        "policy_digest": context.policy_digest,
        "path_closure": list(context.path_closure),
        "response_schema": {
            "candidate": ["decision", "patch_format", "patch"],
            "abstain": ["decision", "reason_code"],
        },
    }
    # canonical_json_bytes rejects NaN/non-JSON values before transport use.
    return canonical_json_bytes(payload).decode("utf-8")


__all__ = ["build_prompt"]
