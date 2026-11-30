"""A chat model that replies from a script."""

from collections.abc import Mapping, Sequence
from typing import Any

from bixi_dispatch_agents.domain.chat_reply import ChatReply
from bixi_dispatch_agents.domain.tool_call import ToolCall


class ScriptedModel:
    """Replies with scripted tool calls, or raises, and records each conversation.

    Attributes:
        replies: Calls to make per reply, or an exception to raise.
        seen: The messages sent with each request.
    """

    def __init__(self, *replies: list[ToolCall] | Exception) -> None:
        """Initialize the model.

        Args:
            *replies: One entry per request.
        """
        self.replies = list(replies)
        self.seen: list[list[Mapping[str, Any]]] = []

    def chat(
        self, messages: Sequence[Mapping[str, Any]], tools: Sequence[Mapping[str, Any]]
    ) -> ChatReply:
        """Return the next scripted reply."""
        self.seen.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return ChatReply("", tuple(reply), 100, 10, 50.0)
