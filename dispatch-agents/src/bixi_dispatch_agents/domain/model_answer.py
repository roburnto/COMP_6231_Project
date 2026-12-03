"""A structured answer from a model, checked against its schema."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ModelAnswer:
    """Values that matched the schema the agent asked for.

    Attributes:
        data: The answer, as an object matching the schema.
        model: Label of the model that answered.
        attempts: Requests it took, more than one if an answer was invalid.
        prompt_tokens: Tokens read over every attempt.
        completion_tokens: Tokens written over every attempt.
        latency_ms: Time spent waiting over every attempt.
    """

    data: dict[str, Any]
    model: str
    attempts: int
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float
