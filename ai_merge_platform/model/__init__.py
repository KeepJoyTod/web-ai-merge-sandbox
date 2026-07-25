"""Local, provider-neutral model proposal boundary."""

from .contracts import (
    GatewayConfigError,
    GatewayRetention,
    ModelGatewayConfig,
    ProposalContext,
    load_model_gateway_config,
)
from .openai_transport import (
    HttpRequest,
    HttpResponse,
    ModelTransportError,
    MtlsHttpClient,
    OpenAIChatCompletionsTransport,
)
from .service import propose
from .transport import ModelTransport

__all__ = [
    "GatewayConfigError",
    "GatewayRetention",
    "HttpRequest",
    "HttpResponse",
    "ModelGatewayConfig",
    "ModelTransportError",
    "ModelTransport",
    "MtlsHttpClient",
    "OpenAIChatCompletionsTransport",
    "ProposalContext",
    "load_model_gateway_config",
    "propose",
]
