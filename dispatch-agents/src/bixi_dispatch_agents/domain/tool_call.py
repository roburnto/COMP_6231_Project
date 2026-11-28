"""A tool call the model asked for."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolCall:
    """One function call from a model reply, not yet checked.

    Attributes:
        name: Name of the tool.
        arguments: Arguments as the model sent them, normally an object.
    """

    name: str
    arguments: Any
