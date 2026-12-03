"""One planner for the whole network, to measure what splitting it into zones costs."""

from collections.abc import Mapping, Sequence
from datetime import datetime

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.services.move_planner import MovePlanner


class CentralPolicy:
    """Plans every station at once with the agents' min-cost flow, then gives out the trucks.

    It sees the same forecast and counts as the agents, but has no zone boundaries, so a move
    may pair any two stations within reach, and needs no contract net. The trucks still belong
    to zones, as in every policy: the plan's moves are taken largest first, each while its
    origin's zone has a free truck, so no move is planned without one.

    Attributes:
        name: "central".
    """

    name = "central"

    def __init__(
        self,
        zones: Mapping[str, Sequence[Station]],
        forecasts: Mapping[datetime, Mapping[str, DemandForecast]],
        truck_capacity: int,
        risk_threshold: int,
        max_move_m: int,
    ) -> None:
        """Initialize the policy.

        Args:
            zones: Stations of each zone.
            forecasts: Forecast per station, by UTC hour.
            truck_capacity: Bikes one truck carries.
            risk_threshold: Projected bikes or docks below which a station is at risk.
            max_move_m: Longest move allowed, in metres.
        """
        self._stations = tuple(s for stations in zones.values() for s in stations)
        self._zone_of = {s.station_id: zone for zone, stations in zones.items() for s in stations}
        self._forecasts = forecasts
        self._capacity = truck_capacity
        self._threshold = risk_threshold
        self._max_move_m = max_move_m

    def plan(
        self,
        now: datetime,
        statuses: Mapping[str, StationStatus],
        free_trucks: Mapping[str, int],
    ) -> list[PlannedMove]:
        """Choose this cycle's moves.

        Args:
            now: UTC time of the cycle.
            statuses: Each station's counts.
            free_trucks: Trucks not on a move, by zone.

        Returns:
            The moves, largest first, each with a free truck of its origin's zone.
        """
        trucks = dict(free_trucks)
        # No overall truck cap in the flow, so every useful move is found, then trucks decide.
        planner = MovePlanner(
            self._capacity, len(self._stations), self._threshold, self._max_move_m
        )
        hour = now.replace(minute=0, second=0, microsecond=0)
        result = planner.plan(self._stations, statuses, self._forecasts.get(hour, {}))
        moves = []
        for move in result.moves:
            zone = self._zone_of.get(move.from_station_id)
            if zone is not None and trucks.get(zone, 0) > 0:
                trucks[zone] -= 1
                moves.append(move)
        return moves
