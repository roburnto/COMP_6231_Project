"""Error raised when a guardrail stops a model request before it is sent."""

from bixi_dispatch_agents.ports.model_unavailable_error import ModelUnavailableError


class ModelBlockedError(ModelUnavailableError):
    """A guardrail refused the request, so callers fall back as if the model were down.

    Attributes:
        reason: Which guardrail, "tokens_per_minute", "cost_cap", "cluster_cost_cap" or
            "breaker_open".
    """

    def __init__(self, reason: str) -> None:
        """Initialize the error.

        Args:
            reason: Which guardrail refused the request.
        """
        super().__init__(f"blocked by {reason}")
        self.reason = reason
