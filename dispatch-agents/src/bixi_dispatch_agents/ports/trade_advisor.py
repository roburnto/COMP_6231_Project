"""Port for whatever advises which bid should win a contract-net call."""

from collections.abc import Mapping
from typing import Protocol

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.award_choice import AwardChoice
from bixi_dispatch_agents.domain.station_balance import StationBalance
from bixi_dispatch_agents.domain.tender import Tender


class TradeAdvisor(Protocol):
    """Picks one of a call's bids and says why, or declines so the rule decides."""

    def advise(
        self,
        tender: Tender,
        stations: Mapping[str, Station],
        target: StationBalance | None = None,
    ) -> AwardChoice | None:
        """Pick a call's winner. May block while a model thinks.

        Args:
            tender: A call with at least one bid.
            stations: Every station by ID.
            target: What the call's station still lacks, with its state, or None.

        Returns:
            A choice whose bid is one of the call's bids, or None if no model chose.
        """
        ...
