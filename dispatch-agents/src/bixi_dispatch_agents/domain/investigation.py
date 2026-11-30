"""The outcome of investigating one suspect."""

from dataclasses import dataclass, field

from bixi_dispatch_agents.domain.anomaly_report import AnomalyReport


@dataclass
class Investigation:
    """A verdict and what reaching it cost.

    Attributes:
        report: The verdict.
        model_unavailable: Whether no model could be reached, so the rules decided.
        no_verdict: Whether the model ran out of steps without reporting, so the rules decided.
        failed_models: Labels of the models that failed, in the order tried.
        tool_calls: Tool calls the model made, valid or not.
        tool_errors: Tool calls rejected by the schema check or by the tool.
        model_requests: Each request as the label of the model asked and its latency.
        prompt_tokens: Tokens the model read, over every request.
        completion_tokens: Tokens the model wrote, over every request.
    """

    report: AnomalyReport
    model_unavailable: bool = False
    no_verdict: bool = False
    failed_models: list[str] = field(default_factory=list)
    tool_calls: int = 0
    tool_errors: int = 0
    model_requests: list[tuple[str, float]] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def model_ms(self) -> list[float]:
        """Latency of each model request, whichever model answered it."""
        return [latency for _, latency in self.model_requests]
