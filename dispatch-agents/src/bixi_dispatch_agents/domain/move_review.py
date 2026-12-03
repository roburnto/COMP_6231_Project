"""The model's verdict on one move of a zone's plan."""

from dataclasses import dataclass

KEEP = "keep"
DROP = "drop"


@dataclass(frozen=True)
class MoveReview:
    """Whether a planned move is kept, its place in the order, and why.

    Attributes:
        index: Position of the move in the solver's plan, from 0.
        verdict: "keep" or "drop".
        rank: Order to carry out the kept moves in, from 1, or None for a dropped move.
        reason: One plain-language sentence for the dispatcher.
    """

    index: int
    verdict: str
    rank: int | None
    reason: str
