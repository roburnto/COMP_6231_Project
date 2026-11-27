"""Interface for storing truck plans."""

from typing import Protocol

from bixi_dispatch_agents.domain.zone_plan import ZonePlan


class PlanSink(Protocol):
    """Keeps every move of each zone's plan."""

    def write(self, plan: ZonePlan) -> bool:
        """Store a plan's moves at the level its state was read at.

        Args:
            plan: The plan.

        Returns:
            Whether every move was stored.
        """
        ...
