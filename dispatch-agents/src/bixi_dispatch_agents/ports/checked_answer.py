"""Port for a model's answer once the shared guardrails have checked it."""

from collections.abc import Mapping
from typing import Any, Protocol


class CheckedAnswer(Protocol):
    """An answer that matches the schema asked for.

    Attributes:
        data: The answer.
        model: Label of the model that answered.
    """

    data: Mapping[str, Any]
    model: str
