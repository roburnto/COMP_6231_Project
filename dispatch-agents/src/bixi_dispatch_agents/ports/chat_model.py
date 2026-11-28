"""Port for a chat model that can call tools."""

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from bixi_dispatch_agents.domain.chat_reply import ChatReply


class ChatModel(Protocol):
    """A model that reads a conversation and replies with text or tool calls."""

    def chat(
        self, messages: Sequence[Mapping[str, Any]], tools: Sequence[Mapping[str, Any]]
    ) -> ChatReply:
        """Send the conversation and return the model's next message.

        Args:
            messages: The conversation so far, as role and content objects.
            tools: Tool definitions the model may call, as JSON schemas.

        Returns:
            The reply.

        Raises:
            ModelUnavailableError: If the model cannot answer.
        """
        ...
