"""The outcome of investigating one suspect."""

from dataclasses import dataclass, field

from bixi_dispatch_agents.domain.anomaly_report import AnomalyReport


@dataclass
class Investigation:
    """A verdict and what reaching it cost.

    Attributes:
        report: The verdict.
        model_unavailable: Whether the model could not be reached, so the rules decided.
        no_verdict: Whether the model ran out of steps without reporting, so the rules decided.
        tool_calls: Tool calls the model made, valid or not.
        tool_errors: Tool calls rejected by the schema check or by the tool.
        model_ms: Latency of each model request.
        prompt_tokens: Tokens the model read, over every request.
        completion_tokens: Tokens the model wrote, over every request.
    """

    report: AnomalyReport
    model_unavailable: bool = False
    no_verdict: bool = False
    tool_calls: int = 0
    tool_errors: int = 0
    model_ms: list[float] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
