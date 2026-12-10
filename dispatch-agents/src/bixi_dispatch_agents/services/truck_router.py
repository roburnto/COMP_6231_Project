"""Turning a zone's planned moves into truck routes, live and in the replay."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import replace

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.route_stop import RouteStop
from bixi_dispatch_agents.domain.truck_route import TruckRoute
from bixi_dispatch_agents.services.move_planner import MovePlanner


class TruckRouter:
    """Gives a zone's moves to its free trucks, chaining stops only when that serves better.

    With one move per truck, each move in priority order takes the free truck that reaches
    its origin first, as a trip of one pickup and one drop. With more, the moves are placed
    one by one, in priority order, by cheapest insertion: each move's pickup and drop go into
    the truck and positions that add the least to the total time until every station is
    served, as long as the truck never holds more than its capacity and the route stays
    within the time limit. A free truck serves a move sooner than a detour on a busy one, so
    stops are chained only when every truck already has work or a pickup lies on the way.
    A move that fits nowhere is left out.

    Time follows the replay's truck: the truck drives to a stop and spends half the handling
    time there before it loads, or the other half before it unloads, then drives on at truck
    speed. Two loads, or two unloads, in a row at one station share one handling. Distances
    are straight lines.
    """

    def __init__(
        self,
        truck_capacity: int,
        moves_per_truck: int,
        max_route_minutes: int,
        handling_minutes: int,
        truck_speed_kmh: float,
    ) -> None:
        """Initialize the router.

        Args:
            truck_capacity: Bikes one truck holds at once.
            moves_per_truck: Most moves one truck may chain in a cycle. 1 keeps single trips.
            max_route_minutes: Longest a chained route may take, from dispatch to its last
                stop. A single trip is always allowed.
            handling_minutes: Minutes to load and unload one move, split between its stops.
            truck_speed_kmh: Average driving speed.
        """
        self._capacity = truck_capacity
        self._moves_per_truck = moves_per_truck
        self._max_minutes = max_route_minutes
        self._handling = handling_minutes
        self._metres_per_minute = truck_speed_kmh * 1000 / 60

    @property
    def moves_per_truck(self) -> int:
        """Most moves one truck may chain in a cycle."""
        return self._moves_per_truck

    def route(
        self,
        moves: Sequence[PlannedMove],
        trucks: Sequence[tuple[int, str | None]],
        stations: Mapping[str, Station],
    ) -> tuple[list[TruckRoute], list[PlannedMove]]:
        """Route one zone's moves over its free trucks.

        Args:
            moves: The zone's moves, in order of priority.
            trucks: Each free truck's index and the station it last stopped at, or None.
            stations: Stations by ID, with coordinates.

        Returns:
            One route per truck given work, in truck order, and the moves left out.
        """
        if self._moves_per_truck <= 1:
            return self._single(moves, trucks, stations)
        position = dict(trucks)
        plans: dict[int, list[RouteStop]] = {truck: [] for truck, _ in trucks}
        left: list[PlannedMove] = []
        for move in moves:
            best: tuple[float, int, list[RouteStop]] | None = None
            for truck, _ in trucks:
                stops = plans[truck]
                if sum(1 for s in stops if s.pickup) >= self._moves_per_truck:
                    continue
                base = self._served_minutes(stops, position[truck], stations)[1]
                for i in range(len(stops) + 1):
                    for j in range(i, len(stops) + 1):
                        candidate = [
                            *stops[:i],
                            RouteStop(move, True),
                            *stops[i:j],
                            RouteStop(move, False),
                            *stops[j:],
                        ]
                        if not self._fits(candidate):
                            continue
                        last, served = self._served_minutes(candidate, position[truck], stations)
                        if stops and last > self._max_minutes:
                            continue
                        added = served - base
                        if best is None or added < best[0]:
                            best = (added, truck, candidate)
            if best is None:
                left.append(move)
            else:
                plans[best[1]] = best[2]
        routes = [
            TruckRoute(
                truck,
                tuple(stops),
                self.drive_minutes(position[truck], stops[0].station_id, stations),
            )
            for truck, stops in plans.items()
            if stops
        ]
        return routes, left

    @staticmethod
    def label(routes: Sequence[TruckRoute]) -> list[PlannedMove]:
        """List the routed moves with their truck and stop positions, in route order.

        Args:
            routes: The routes.

        Returns:
            Each move once, marked with its truck and the positions of its two stops.
        """
        labelled: list[PlannedMove] = []
        for route in routes:
            pickups = {}
            for index, stop in enumerate(route.stops):
                if stop.pickup:
                    pickups[id(stop.move)] = index
                else:
                    labelled.append(
                        replace(
                            stop.move,
                            truck=route.truck,
                            pickup_stop=pickups[id(stop.move)],
                            drop_stop=index,
                        )
                    )
        return labelled

    def before(self, stop: RouteStop) -> int:
        """Minutes a truck spends at a stop before it loads or unloads.

        Args:
            stop: The stop.

        Returns:
            Half the handling time, rounded down for a pickup and up for a drop.
        """
        half = self._handling // 2
        return half if stop.pickup else self._handling - half

    def leg_minutes(
        self, previous: RouteStop, stop: RouteStop, stations: Mapping[str, Station]
    ) -> int:
        """Minutes from one stop's action to the next stop's action.

        Args:
            previous: The stop just done.
            stop: The next stop.
            stations: Stations by ID, with coordinates.

        Returns:
            The drive plus the handling before the next action, at least one minute, or 0
            when the truck loads or unloads again at the same station, in one handling.
        """
        if previous.station_id == stop.station_id and previous.pickup == stop.pickup:
            return 0
        if previous.move is stop.move:
            metres = previous.move.distance_m
        else:
            metres = self.metres(previous.station_id, stop.station_id, stations)
        return self.travel_minutes(metres, stop)

    def travel_minutes(self, metres: float, stop: RouteStop) -> int:
        """Minutes to drive a distance and do the handling before a stop's action.

        Args:
            metres: The distance.
            stop: The stop driven to.

        Returns:
            Whole minutes, at least one.
        """
        return max(1, math.ceil(metres / self._metres_per_minute) + self.before(stop))

    def drive_minutes(
        self, position: str | None, station_id: str, stations: Mapping[str, Station]
    ) -> int:
        """Minutes a truck drives empty to a station.

        Args:
            position: Where the truck last stopped, or None before its first route.
            station_id: The station.
            stations: Stations by ID, with coordinates.

        Returns:
            Whole minutes, 0 when the position is unknown.
        """
        if position is None:
            return 0
        return math.ceil(self.metres(position, station_id, stations) / self._metres_per_minute)

    def _single(
        self,
        moves: Sequence[PlannedMove],
        trucks: Sequence[tuple[int, str | None]],
        stations: Mapping[str, Station],
    ) -> tuple[list[TruckRoute], list[PlannedMove]]:
        """Give each move, in order, the free truck nearest its origin.

        Args:
            moves: The zone's moves, in order of priority.
            trucks: Each free truck's index and last stop.
            stations: Stations by ID, with coordinates.

        Returns:
            One two-stop route per move that got a truck, and the moves left out.
        """
        free = list(trucks)
        routes: list[TruckRoute] = []
        left: list[PlannedMove] = []
        for move in moves:
            if not free:
                left.append(move)
                continue
            best: tuple[int, int] | None = None
            for index, (_, position) in enumerate(free):
                minutes = self.drive_minutes(position, move.from_station_id, stations)
                if best is None or minutes < best[1]:
                    best = (index, minutes)
            assert best is not None
            truck, _ = free.pop(best[0])
            routes.append(
                TruckRoute(truck, (RouteStop(move, True), RouteStop(move, False)), best[1])
            )
        return routes, left

    def _fits(self, stops: Sequence[RouteStop]) -> bool:
        """Whether the planned load stays within the truck's capacity at every stop.

        Args:
            stops: A route.

        Returns:
            True if the truck never holds more than its capacity.
        """
        load = 0
        for stop in stops:
            load += stop.change
            if load > self._capacity:
                return False
        return True

    def _served_minutes(
        self, stops: Sequence[RouteStop], position: str | None, stations: Mapping[str, Station]
    ) -> tuple[int, int]:
        """Time a route takes, and the sum of the times its drops happen.

        Args:
            stops: A route, possibly empty.
            position: Where the truck starts.
            stations: Stations by ID, with coordinates.

        Returns:
            The minute of the last action, and the sum of the drops' minutes, both from
            dispatch.
        """
        if not stops:
            return 0, 0
        at = self.drive_minutes(position, stops[0].station_id, stations) + self.before(stops[0])
        served = 0
        for index, stop in enumerate(stops):
            if index:
                at += self.leg_minutes(stops[index - 1], stop, stations)
            if not stop.pickup:
                served += at
        return at, served

    @staticmethod
    def metres(a: str, b: str, stations: Mapping[str, Station]) -> int:
        """Straight-line distance between two stations, 0 if either has no position.

        Args:
            a: One station's ID.
            b: The other's.
            stations: Stations by ID, with coordinates.

        Returns:
            The distance in metres.
        """
        if a == b:
            return 0
        first, second = stations.get(a), stations.get(b)
        if first is None or second is None or first.latitude is None or second.latitude is None:
            return 0
        return MovePlanner.distance_m(first, second)
