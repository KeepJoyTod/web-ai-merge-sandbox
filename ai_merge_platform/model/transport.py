"""Provider-neutral, injected model transport contract.

No HTTP implementation is supplied here.  Production provider clients must be
constructed by a separate trusted adapter and injected into ``propose``.
"""

from __future__ import annotations

from typing import Protocol


class ModelTransport(Protocol):
    """Minimal synchronous request seam used by the local proposal service."""

    def request(self, *, prompt: str, provider_config_fingerprint: str) -> str:
        """Return a structured model response or raise a transport exception."""


__all__ = ["ModelTransport"]
