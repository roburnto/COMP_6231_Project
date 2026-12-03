"""Serving one station at risk from the nearest station in its zone that can help."""

from collections import Counter
from collections.abc import Mapping, Sequence

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.services.move_planner import MovePlanner


class NearestHelper:
    """Plans one move that brings a station at risk back toward half of its bikes plus docks.

    A station short of bikes gets them from the nearest station holding more than half of its
    bikes plus docks, and a station short of docks sends bikes to the nearest one holding less
    than half. A move is at most a truckload. The rule baselines share it, so they differ only
    in which stations they choose to serve.
    """

    def __init__(self, truck_capacity: int, risk_threshold: int, max_move_m: int) -> None:
        """Initialize the helper.

        Args:
            truck_capacity: Bikes one truck carries.
            risk_threshold: Bikes below which a station is short of bikes rather than docks.
            max_move_m: Longest move allowed, in metres.
        """
        self._capacity = truck_capacity
        self._threshold = risk_threshold
        self._max_move_m = max_move_m

    def serve(
        self,
        station: Station,
        known: Sequence[Station],
        statuses: Mapping[str, StationStatus],
        given: Counter[str],
        reason: str,
    ) -> PlannedMove | None:
        """Plan one move for a station at risk, from or to its nearest helper.

        Args:
            station: The station at risk.
            known: Stations that may help, with counts.
            statuses: Each station's counts.
            given: Bikes already given (positive) or taken (negative) this cycle, changed in
                place when a move is planned.
            reason: Why the move is needed, stored on the move.

        Returns:
            The move, or None if no station within reach can help.
        """
        status = statuses[station.station_id]
        target = (status.bikes_available + status.docks_available) // 2
        needs_bikes = status.bikes_available < self._threshold
        need = (
            (target - status.bikes_available) if needs_bikes else (status.bikes_available - target)
        )
        need -= abs(given[station.station_id])
        if need <= 0:
            return None
        best: tuple[int, Station, int] | None = None
        for other in known:
            if other.station_id == station.station_id:
                continue
            other_status = statuses[other.station_id]
            other_target = (other_status.bikes_available + other_status.docks_available) // 2
            if needs_bikes:
                spare = other_status.bikes_available - other_target - given[other.station_id]
            else:
                spare = other_target - other_status.bikes_available + given[other.station_id]
            if spare <= 0:
                continue
            distance = MovePlanner.distance_m(station, other)
            if distance <= self._max_move_m and (best is None or distance < best[0]):
                best = (distance, other, spare)
        if best is None:
            return None
        distance, helper, spare = best
        bikes = min(need, spare, self._capacity)
        if needs_bikes:
            origin, destination = helper, station
            given[helper.station_id] += bikes
            given[station.station_id] -= bikes
        else:
            origin, destination = station, helper
            given[station.station_id] += bikes
            given[helper.station_id] -= bikes
        return PlannedMove(
            from_station_id=origin.station_id,
            to_station_id=destination.station_id,
            bikes=bikes,
            distance_m=distance,
            reason=reason,
        )
