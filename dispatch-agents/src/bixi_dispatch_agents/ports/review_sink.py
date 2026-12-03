"""Interface for storing the model's review beside a stored plan."""

from typing import Protocol

from bixi_dispatch_agents.domain.plan_review import PlanReview
from bixi_dispatch_agents.domain.zone_plan import ZonePlan


class ReviewSink(Protocol):
    """Adds the verdicts to the rows a plan's moves were stored in."""

    def write(self, plan: ZonePlan, review: PlanReview) -> bool:
        """Store each move's verdict, order and reason on the move's own row.

        Args:
            plan: The plan as it was stored, with a fixed ID on every move.
            review: A review with one verdict per move.

        Returns:
            Whether every verdict was stored.
        """
        ...
