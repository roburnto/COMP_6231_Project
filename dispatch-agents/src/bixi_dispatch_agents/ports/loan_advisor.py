"""Port for whatever chooses which zone lends a truck to a zone short of trucks."""

from collections.abc import Sequence
from typing import Protocol

from bixi_dispatch_agents.domain.model_choice import ModelChoice
from bixi_dispatch_agents.domain.zone_need import ZoneNeed


class LoanAdvisor(Protocol):
    """Picks a lender among the zones that can spare a truck, or none, and says why."""

    def advise(
        self, borrower: ZoneNeed, lenders: Sequence[ZoneNeed], situation: str | None
    ) -> ModelChoice | None:
        """Pick a lender. May block while a model thinks.

        Args:
            borrower: The zone short of trucks.
            lenders: Zones that can spare a truck, nearest first.
            situation: A known event or demand surge in the borrower's zone, or None.

        Returns:
            A choice whose option is a lender's zone or "none", or None if no model answered.
        """
        ...
