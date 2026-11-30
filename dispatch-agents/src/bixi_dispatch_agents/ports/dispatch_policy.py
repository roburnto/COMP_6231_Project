"""Interface for choosing truck moves during a replay."""

from collections.abc import Mapping
from datetime import datetime
from typing import Protocol

from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.planned_move import PlannedMove


class DispatchPolicy(Protocol):
    """Chooses truck moves from the stations' counts, as one replay compares them.

    Attributes:
        name: Short name used in the report.
    """

    name: str

    def plan(
        self,
        now: datetime,
        statuses: Mapping[str, StationStatus],
        free_trucks: Mapping[str, int],
    ) -> list[PlannedMove]:
        """Choose this cycle's moves.

        Args:
            now: UTC time of the cycle.
            statuses: Each station's counts, including moves already on their way.
            free_trucks: Trucks not on a move, by zone.

        Returns:
            Moves in order of priority. Each needs a free truck of its origin's zone.
        """
        ...
