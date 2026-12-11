"""Planning truck moves inside a zone as a min-cost flow."""

import dataclasses
import math
from collections import Counter
from collections.abc import Mapping, Sequence

import networkx as nx
from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.depletion import minutes_until_empty
from bixi_dispatch_agents.domain.plan_result import PlanResult
from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.projection import Projection
from bixi_dispatch_agents.domain.station_balance import BIKES, DOCKS, StationBalance

_NO_DEMAND = DemandForecast(departures=0.0, arrivals=0.0)
_EARTH_RADIUS_M = 6_371_000


class MovePlanner:
    """Moves bikes from stations above their target to stations below it, nearest first.

    A station's bikes at the end of the hour are its bikes now plus forecast arrivals minus
    forecast departures, as on the board. A station is at risk when fewer than the threshold
    of bikes or docks are projected. Each station's target is half of its bikes plus docks,
    since disabled docks make capacity unreliable. Only moves that help a station at risk are
    allowed. The total is capped by the zone's trucks, and among plans moving the most bikes
    the one with the shortest total distance is chosen. Each truck makes one trip per cycle, so
    only that plan's largest moves are kept, one per truck. Whatever the zone cannot solve itself
    is returned as shortages and spares, for trading with other zones by contract net.
    """

    def __init__(
        self,
        truck_capacity: int,
        trucks: int,
        risk_threshold: int,
        max_move_m: int,
    ) -> None:
        """Initialize the planner.

        Args:
            truck_capacity: Bikes one truck carries, which bounds each move.
            trucks: Truck trips the zone has per cycle.
            risk_threshold: Projected bikes or docks below which a station is at risk.
            max_move_m: Longest move allowed, in metres.
        """
        self._truck_capacity = truck_capacity
        self._trucks = trucks
        self._budget = truck_capacity * trucks
        self._risk_threshold = risk_threshold
        self._max_move_m = max_move_m

    def plan(
        self,
        stations: Sequence[Station],
        statuses: Mapping[str, StationStatus],
        forecasts: Mapping[str, DemandForecast],
        risk_threshold: int | None = None,
    ) -> PlanResult:
        """Plan one cycle's moves for a zone.

        Args:
            stations: The zone's stations.
            statuses: Latest state by station ID.
            forecasts: Forecast for the hour by station ID.
            risk_threshold: This cycle's threshold, such as a higher one during an event, or
                None for the usual one.

        Returns:
            The moves, largest first, the number of in-service stations at risk, and what
            is left short or spare for trading with other zones.
        """
        threshold = self._risk_threshold if risk_threshold is None else risk_threshold
        projections = [
            projection
            for station in stations
            if (projection := self._project(station, statuses, forecasts, threshold)) is not None
        ]
        at_risk = sum(1 for p in projections if p.empty_risk or p.full_risk)
        located = [p for p in projections if p.station.latitude is not None]
        donors = [p for p in located if self._supply(p) > 0]
        receivers = [p for p in located if self._demand(p) > 0]
        graph = nx.DiGraph()
        graph.add_edge("source", "trucks", capacity=self._budget, weight=0)
        for donor in donors:
            for receiver in receivers:
                if not (donor.full_risk or receiver.empty_risk):
                    continue
                distance = self.distance_m(donor.station, receiver.station)
                if distance > self._max_move_m:
                    continue
                graph.add_edge(
                    ("from", donor.station.station_id),
                    ("to", receiver.station.station_id),
                    capacity=self._truck_capacity,
                    weight=distance,
                )
        for donor in donors:
            node = ("from", donor.station.station_id)
            if graph.has_node(node):
                graph.add_edge("trucks", node, capacity=self._supply(donor), weight=0)
        for receiver in receivers:
            node = ("to", receiver.station.station_id)
            if graph.has_node(node):
                graph.add_edge(node, "sink", capacity=self._demand(receiver), weight=0)
        flow = nx.max_flow_min_cost(graph, "source", "sink") if graph.has_node("sink") else {}
        by_id = {p.station.station_id: p for p in located}
        moves = [
            self._move(by_id[origin[1]], by_id[destination[1]], bikes, graph)
            for origin, targets in flow.items()
            if isinstance(origin, tuple) and origin[0] == "from"
            for destination, bikes in targets.items()
            if bikes > 0
        ]
        moves.sort(key=lambda m: (-m.bikes, m.distance_m, m.from_station_id, m.to_station_id))
        # Each truck makes one trip per cycle, so only the largest moves get a truck, and the
        # rest is left short or spare for contract net.
        moves = self._explained(moves[: self._trucks], by_id)
        shortages, spares = self._leftovers(donors, receivers, moves)
        return PlanResult(
            tuple(moves), at_risk, shortages, spares, max(0, self._trucks - len(moves))
        )

    @staticmethod
    def distance_m(a: Station, b: Station) -> int:
        """Great-circle distance between two stations.

        Args:
            a: One station, with coordinates.
            b: The other station, with coordinates.

        Returns:
            The distance in whole metres.
        """
        lat1, lon1, lat2, lon2 = map(
            math.radians, (a.latitude, a.longitude, b.latitude, b.longitude)
        )
        h = (
            math.sin((lat2 - lat1) / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
        )
        return round(2 * _EARTH_RADIUS_M * math.asin(math.sqrt(h)))

    def _leftovers(
        self,
        donors: Sequence[Projection],
        receivers: Sequence[Projection],
        moves: Sequence[PlannedMove],
    ) -> tuple[tuple[StationBalance, ...], tuple[StationBalance, ...]]:
        """Find what the zone's own moves leave short at stations at risk, and spare elsewhere.

        Args:
            donors: Stations above their target.
            receivers: Stations below their target.
            moves: The zone's own moves.

        Returns:
            Shortages at stations at risk, largest first, and spares at stations not at risk.
        """
        given = Counter[str]()
        taken = Counter[str]()
        for move in moves:
            given[move.from_station_id] += move.bikes
            taken[move.to_station_id] += move.bikes
        shortages: list[StationBalance] = []
        spares: list[StationBalance] = []
        # A donor left above target is short of docks if at risk, and otherwise spares bikes.
        for donor in donors:
            left = self._supply(donor) - given[donor.station.station_id]
            if left > 0:
                balance = self._balance(donor, DOCKS if donor.full_risk else BIKES, left)
                (shortages if donor.full_risk else spares).append(balance)
        # A receiver left below target is short of bikes if at risk, and otherwise spares docks.
        for receiver in receivers:
            left = self._demand(receiver) - taken[receiver.station.station_id]
            if left > 0:
                balance = self._balance(receiver, BIKES if receiver.empty_risk else DOCKS, left)
                (shortages if receiver.empty_risk else spares).append(balance)
        shortages.sort(key=lambda s: (-s.bikes, s.station_id))
        spares.sort(key=lambda s: s.station_id)
        return tuple(shortages), tuple(spares)

    def _project(
        self,
        station: Station,
        statuses: Mapping[str, StationStatus],
        forecasts: Mapping[str, DemandForecast],
        threshold: int,
    ) -> Projection | None:
        """Project one station to the end of the hour.

        Args:
            station: The station.
            statuses: Latest state by station ID.
            forecasts: Forecast for the hour by station ID.
            threshold: Projected bikes or docks below which the station is at risk.

        Returns:
            The projection, or None if the station has no state or is out of service.
        """
        status = statuses.get(station.station_id)
        if status is None or not status.in_service:
            return None
        demand = forecasts.get(station.station_id, _NO_DEMAND)
        net = demand.arrivals - demand.departures
        projected_bikes = status.bikes_available + net
        projected_docks = status.docks_available - net
        return Projection(
            station=station,
            bikes=status.bikes_available,
            docks=status.docks_available,
            projected_bikes=projected_bikes,
            projected_docks=projected_docks,
            target=(status.bikes_available + status.docks_available) // 2,
            empty_risk=projected_bikes < threshold,
            full_risk=projected_docks < threshold,
        )

    @staticmethod
    def _balance(projection: Projection, kind: str, bikes: int) -> StationBalance:
        """Describe what is left at a station, with its state for whoever trades it.

        Args:
            projection: The station's projection.
            kind: "bikes" or "docks".
            bikes: Bikes short or spare.

        Returns:
            The balance, with the station's bikes, docks and net change this hour.
        """
        return StationBalance(
            projection.station.station_id,
            kind,
            bikes,
            projection.bikes,
            projection.docks,
            round(projection.projected_bikes - projection.bikes, 1),
        )

    def with_trips(self, trips: int) -> "MovePlanner":
        """Copy the planner with another number of truck trips, such as after a loan.

        Args:
            trips: Truck trips the zone has this cycle.

        Returns:
            The same planner with that budget.
        """
        return MovePlanner(self._truck_capacity, trips, self._risk_threshold, self._max_move_m)

    @staticmethod
    def _supply(projection: Projection) -> int:
        """Bikes a station can give without falling below its target.

        Args:
            projection: The station's projection.

        Returns:
            Bikes it can give, at most the bikes it holds now.
        """
        spare = math.floor(projection.projected_bikes - projection.target)
        return max(0, min(projection.bikes, spare))

    @staticmethod
    def _demand(projection: Projection) -> int:
        """Bikes a station can take without rising above its target.

        Args:
            projection: The station's projection.

        Returns:
            Bikes it can take, at most the docks it has free now.
        """
        missing = math.floor(projection.target - projection.projected_bikes)
        return max(0, min(projection.docks, missing))

    @staticmethod
    def _explained(
        moves: Sequence[PlannedMove], by_id: Mapping[str, Projection]
    ) -> list[PlannedMove]:
        """Rewrite each move's reason as sentences that also say why it sits where it does.

        Args:
            moves: The kept moves, largest first.
            by_id: Projection of each station by ID.

        Returns:
            The same moves, in the same order, with the reason rewritten.
        """
        explained = []
        for position, move in enumerate(moves):
            donor = by_id[move.from_station_id].station.name
            receiver = by_id[move.to_station_id].station.name
            if position == 0:
                order = (
                    "It goes first because it moves the most bikes of this zone's moves"
                    if len(moves) > 1
                    else "It is the only move planned for this zone this cycle"
                )
            else:
                before = moves[position - 1]
                if before.bikes > move.bikes:
                    order = f"It comes after the move of {before.bikes} bikes, since it moves fewer"
                else:
                    order = (
                        f"It moves as many bikes as the move before it, over "
                        f"{move.distance_m} m, which is no shorter, so it is ranked after it"
                    )
            explained.append(
                dataclasses.replace(
                    move,
                    reason=(
                        f"{move.reason} The truck takes {move.bikes} bikes from {donor} to "
                        f"{receiver}, {move.distance_m} m away. {order}."
                    ),
                )
            )
        return explained

    @staticmethod
    def _runs_out(minutes: int | None, what: str = "bikes") -> str:
        """Say when a count reaches zero at the forecast rate, if within the hour.

        Args:
            minutes: Minutes until zero, or None when it does not within the hour.
            what: "bikes" or "docks".

        Returns:
            A clause to append to the sentence, or an empty string.
        """
        if minutes is None:
            return ""
        if minutes == 0:
            return f", and has no {what} now"
        return f", running out of {what} in about {minutes} min at the forecast rate"

    @staticmethod
    def _move(
        donor: Projection, receiver: Projection, bikes: int, graph: nx.DiGraph
    ) -> PlannedMove:
        """Describe one move, naming the station at risk that it helps.

        Args:
            donor: Projection of the station bikes are taken from.
            receiver: Projection of the station bikes are left at.
            bikes: Bikes moved.
            graph: The flow network, for the move's distance.

        Returns:
            The move.
        """
        if receiver.empty_risk:
            soon = minutes_until_empty(receiver.bikes, receiver.projected_bikes - receiver.bikes)
            reason = (
                f"{receiver.station.name} has {receiver.bikes} bikes and is projected to have "
                f"{max(0.0, receiver.projected_bikes):.1f} within the hour"
                f"{MovePlanner._runs_out(soon)}."
            )
        else:
            soon = minutes_until_empty(donor.docks, donor.projected_docks - donor.docks)
            reason = (
                f"{donor.station.name} has {donor.docks} free docks and is projected to have "
                f"{max(0.0, donor.projected_docks):.1f} within the hour"
                f"{MovePlanner._runs_out(soon, 'docks')}."
            )
        distance = graph[("from", donor.station.station_id)][("to", receiver.station.station_id)]
        return PlannedMove(
            from_station_id=donor.station.station_id,
            to_station_id=receiver.station.station_id,
            bikes=bikes,
            distance_m=distance["weight"],
            reason=reason,
        )
