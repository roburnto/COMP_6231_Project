"""Port for whatever advises a zone how much of its spare to offer other zones."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.plan_result import PlanResult
from bixi_dispatch_agents.domain.spare_limit import SpareLimit


class BidAdvisor(Protocol):
    """Sets how much of each spare station a zone offers, or declines so the rule decides."""

    def advise(
        self,
        zone: str,
        result: PlanResult,
        stations: Mapping[str, Station],
        events: Mapping[str, Sequence[str]],
    ) -> list[SpareLimit] | None:
        """Set the zone's limits. May block while a model thinks.

        Args:
            zone: The zone that bids.
            result: The zone's plan this cycle, with its spares.
            stations: Every station by ID.
            events: Known events soon near each spare station, by station ID.

        Returns:
            One limit per spare station it decided on, or None if no model decided.
        """
        ...
