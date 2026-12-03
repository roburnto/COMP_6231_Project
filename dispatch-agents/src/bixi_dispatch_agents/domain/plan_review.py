"""A model's review of one zone's plan."""

from dataclasses import dataclass

from bixi_dispatch_agents.domain.move_review import KEEP, MoveReview


@dataclass(frozen=True)
class PlanReview:
    """The verdict on every move of a plan.

    Attributes:
        moves: One verdict per move of the plan, in the plan's order.
        model: Label of the model that reviewed it, or "rules" when no model answered and
            the solver's plan stands.
        reused: Whether the verdicts were copied from an earlier plan with the same moves,
            without asking a model.
    """

    moves: tuple[MoveReview, ...]
    model: str
    reused: bool = False

    @property
    def kept_in_order(self) -> list[int]:
        """Positions of the kept moves in the plan, in the order the model gave."""
        kept = [m for m in self.moves if m.verdict == KEEP and m.rank is not None]
        return [m.index for m in sorted(kept, key=lambda m: m.rank or 0)]

    @property
    def dropped(self) -> int:
        """Moves the model dropped."""
        return sum(1 for m in self.moves if m.verdict != KEEP)
