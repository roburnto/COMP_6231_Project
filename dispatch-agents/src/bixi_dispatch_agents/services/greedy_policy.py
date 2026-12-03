"""The greedy rules baseline: fix the worst station now from its nearest neighbour."""

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.services.nearest_helper import NearestHelper


class GreedyPolicy:
    """Serves stations at risk now, most urgent first, from the nearest station that can help.

    It looks only at current counts, with no forecast and no trading between zones. A station
    is at risk when its bikes or docks are below the threshold. A station short of bikes gets
    them from the nearest station in its zone holding more than half of its bikes plus docks,
    and a station short of docks sends bikes to the nearest one holding less than half. Each
    move is at most a truckload and uses one of the zone's free trucks.

    Attributes:
        name: "greedy".
    """

    name = "greedy"

    def __init__(
        self,
        zones: Mapping[str, Sequence[Station]],
        truck_capacity: int,
        risk_threshold: int,
        max_move_m: int,
    ) -> None:
        """Initialize the policy.

        Args:
            zones: Stations of each zone.
            truck_capacity: Bikes one truck carries.
            risk_threshold: Bikes or docks below which a station is at risk.
            max_move_m: Longest move allowed, in metres.
        """
        self._zones = {
            zone: tuple(s for s in stations if s.latitude is not None)
            for zone, stations in zones.items()
        }
        self._threshold = risk_threshold
        self._helper = NearestHelper(truck_capacity, risk_threshold, max_move_m)

    def plan(
        self,
        now: datetime,
        statuses: Mapping[str, StationStatus],
        free_trucks: Mapping[str, int],
    ) -> list[PlannedMove]:
        """Choose this cycle's moves, zone by zone.

        Args:
            now: UTC time of the cycle.
            statuses: Each station's counts.
            free_trucks: Trucks not on a move, by zone.

        Returns:
            The moves, most urgent first within each zone.
        """
        moves: list[PlannedMove] = []
        for zone, stations in sorted(self._zones.items()):
            trucks = free_trucks.get(zone, 0)
            known = [s for s in stations if s.station_id in statuses]
            at_risk = sorted(
                (s for s in known if self._short(statuses[s.station_id])),
                key=lambda s: (self._urgency(statuses[s.station_id]), s.station_id),
            )
            # Bikes given or taken this cycle, so one station is not used beyond its spare.
            given = Counter[str]()
            for station in at_risk:
                if trucks <= 0:
                    break
                move = self._helper.serve(
                    station, known, statuses, given, f"Greedy: {station.name} is at risk now"
                )
                if move is not None:
                    moves.append(move)
                    trucks -= 1
        return moves

    def _short(self, status: StationStatus) -> bool:
        """Whether a station is at risk now.

        Args:
            status: Its counts.

        Returns:
            Whether its bikes or docks are below the threshold.
        """
        return status.bikes_available < self._threshold or (
            status.docks_available < self._threshold
        )

    @staticmethod
    def _urgency(status: StationStatus) -> int:
        """Rank stations at risk, lowest first.

        Args:
            status: Its counts.

        Returns:
            The smaller of its bikes and docks.
        """
        return min(status.bikes_available, status.docks_available)
