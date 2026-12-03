"""The option a model chose."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelChoice:
    """One of the offered options, with the model's reason.

    Attributes:
        option_id: ID of the chosen option, always one of those offered.
        reason: The model's one-line reason.
        model: Label of the model that chose.
    """

    option_id: str
    reason: str
    model: str
