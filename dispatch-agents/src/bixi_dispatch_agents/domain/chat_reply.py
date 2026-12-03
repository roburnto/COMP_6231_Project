"""One reply from a model, local or hosted."""

from dataclasses import dataclass

from bixi_dispatch_agents.domain.tool_call import ToolCall


@dataclass(frozen=True)
class ChatReply:
    """The model's message, its tool calls and what the request cost.

    Attributes:
        content: Text of the reply, often empty when it calls tools.
        tool_calls: Tool calls in the reply.
        prompt_tokens: Tokens the model read.
        completion_tokens: Tokens the model wrote.
        latency_ms: Time the request took.
        cost_usd: What the provider charged for the request, if it says.
    """

    content: str
    tool_calls: tuple[ToolCall, ...]
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float
    cost_usd: float | None = None
