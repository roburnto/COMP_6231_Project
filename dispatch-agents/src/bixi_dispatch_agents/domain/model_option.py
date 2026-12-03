"""One option the model may choose between."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelOption:
    """An option the agent's code offers, such as keeping or dropping a move.

    Attributes:
        option_id: Short ID the model answers with.
        summary: What the option means, in a sentence the model reads.
    """

    option_id: str
    summary: str
