"""The baseline that moves no bikes."""

from collections.abc import Mapping
from datetime import datetime

from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.planned_move import PlannedMove


class NoDispatchPolicy:
    """Leaves every station to its riders, as a replay's reference.

    Attributes:
        name: "nothing".
    """

    name = "nothing"

    def plan(
        self,
        now: datetime,
        statuses: Mapping[str, StationStatus],
        free_trucks: Mapping[str, int],
    ) -> list[PlannedMove]:
        """Choose no moves.

        Args:
            now: UTC time of the cycle.
            statuses: Each station's counts.
            free_trucks: Trucks not on a move, by zone.

        Returns:
            No moves.
        """
        return []
