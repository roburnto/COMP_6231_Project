"""A tool call the model asked for."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolCall:
    """One function call from a model reply, not yet checked.

    Attributes:
        name: Name of the tool.
        arguments: Arguments as the model sent them, normally an object or a JSON string.
        call_id: ID that ties the tool's result to this call, as OpenAI-style APIs need.
    """

    name: str
    arguments: Any
    call_id: str = ""
