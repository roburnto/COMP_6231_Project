"""A baseline that emulates BIXI's own priority rules, as published by Silva, Aloise and Jena."""

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.services.move_planner import MovePlanner
from bixi_dispatch_agents.services.nearest_helper import NearestHelper

WALK_M = 600


class PriorityPolicy:
    """Chooses stations to serve in the order of BIXI's priority scheme, then fixes each one.

    Silva, Aloise and Jena (CIRRELT-2022-16, section 5.1 and figure 4) describe BIXI's
    planners' rules, as told to them, in three parts. The rebalancing capacity per cycle here
    is the trucks free in the whole network.

    1. Critical stations: empty with every station within 600 m (a 10 to 15 minute walk) also
       empty, or full with every one within 600 m also full. Nearest to a metro first.
    2. Other unbalanced stations with a metro station within 600 m, nearest to it first.
    3. Other unbalanced stations within 600 m of a station chosen above, most unbalanced first.

    Unbalanced stations that fit none of these are left alone, as the paper notes. A station is
    unbalanced when its bikes or docks are below the threshold, as for the greedy rule, since
    BIXI's own intervals are set by hand and not published. Each chosen station is fixed as the
    greedy rule fixes it, from the nearest helper in its zone with one of the zone's trucks.
    Like greedy, it reads current counts only, with no forecast and no trading between zones.

    Attributes:
        name: "bixi-priority".
    """

    name = "bixi-priority"

    def __init__(
        self,
        zones: Mapping[str, Sequence[Station]],
        metro: Sequence[Station],
        truck_capacity: int,
        risk_threshold: int,
        max_move_m: int,
    ) -> None:
        """Initialize the policy, and find each station's neighbours and nearest metro once.

        Args:
            zones: Stations of each zone.
            metro: Metro stations, with coordinates. Empty leaves out the second part.
            truck_capacity: Bikes one truck carries.
            risk_threshold: Bikes or docks below which a station is unbalanced.
            max_move_m: Longest move allowed, in metres.
        """
        self._zone_stations = {
            zone: tuple(s for s in stations if s.latitude is not None)
            for zone, stations in zones.items()
        }
        self._zone_of = {
            s.station_id: zone for zone, stations in self._zone_stations.items() for s in stations
        }
        located = [s for stations in self._zone_stations.values() for s in stations]
        self._stations = {s.station_id: s for s in located}
        self._threshold = risk_threshold
        self._helper = NearestHelper(truck_capacity, risk_threshold, max_move_m)
        self._neighbours: dict[str, tuple[str, ...]] = {s.station_id: () for s in located}
        for i, a in enumerate(located):
            for b in located[i + 1 :]:
                if MovePlanner.distance_m(a, b) <= WALK_M:
                    self._neighbours[a.station_id] += (b.station_id,)
                    self._neighbours[b.station_id] += (a.station_id,)
        metro_located = [m for m in metro if m.latitude is not None]
        self._metro_m = {
            s.station_id: min(
                (MovePlanner.distance_m(s, m) for m in metro_located), default=math.inf
            )
            for s in located
        }

    def plan(
        self,
        now: datetime,
        statuses: Mapping[str, StationStatus],
        free_trucks: Mapping[str, int],
    ) -> list[PlannedMove]:
        """Choose this cycle's moves, part by part, until the trucks run out.

        Args:
            now: UTC time of the cycle.
            statuses: Each station's counts.
            free_trucks: Trucks not on a move, by zone.

        Returns:
            The moves, in the order the parts chose their stations.
        """
        trucks = dict(free_trucks)
        known = {
            zone: tuple(s for s in stations if s.station_id in statuses)
            for zone, stations in self._zone_stations.items()
        }
        unbalanced = {
            station_id
            for station_id in self._stations
            if station_id in statuses and self._short(statuses[station_id])
        }
        critical = sorted(
            (s for s in unbalanced if self._critical(s, statuses)),
            key=lambda s: (self._metro_m[s], self._urgency(statuses[s]), s),
        )
        near_metro = sorted(
            (s for s in unbalanced - set(critical) if self._metro_m[s] <= WALK_M),
            key=lambda s: (self._metro_m[s], self._urgency(statuses[s]), s),
        )
        given = Counter[str]()
        moves: list[PlannedMove] = []
        chosen: list[str] = []
        for part, ordered in (("critical", critical), ("near a metro", near_metro)):
            self._serve_all(ordered, part, statuses, known, trucks, given, moves, chosen)
        taken = set(critical) | set(near_metro)
        nearby = sorted(
            {n for s in chosen for n in self._neighbours[s] if n in unbalanced and n not in taken},
            key=lambda s: (-self._imbalance(statuses[s]), s),
        )
        self._serve_all(
            nearby, "next to a chosen station", statuses, known, trucks, given, moves, chosen
        )
        return moves

    def _serve_all(
        self,
        ordered: Sequence[str],
        part: str,
        statuses: Mapping[str, StationStatus],
        known: Mapping[str, Sequence[Station]],
        trucks: dict[str, int],
        given: Counter[str],
        moves: list[PlannedMove],
        chosen: list[str],
    ) -> None:
        """Serve stations in order while their zones have free trucks.

        Args:
            ordered: Station IDs in priority order.
            part: Which part of the scheme chose them, for the move's reason.
            statuses: Each station's counts.
            known: Each zone's stations with counts.
            trucks: Free trucks by zone, changed in place.
            given: Bikes given or taken this cycle, changed in place.
            moves: Moves so far, extended in place.
            chosen: Stations served so far, extended in place.
        """
        for station_id in ordered:
            if sum(trucks.values()) <= 0:
                return
            zone = self._zone_of[station_id]
            if trucks.get(zone, 0) <= 0:
                continue
            station = self._stations[station_id]
            move = self._helper.serve(
                station,
                known[zone],
                statuses,
                given,
                f"BIXI-style priority: {station.name} is {part}",
            )
            if move is None:
                continue
            trucks[self._zone_of[move.from_station_id]] -= 1
            moves.append(move)
            chosen.append(station_id)

    def _critical(self, station_id: str, statuses: Mapping[str, StationStatus]) -> bool:
        """Whether a station and every station within walking distance are empty, or all full.

        Args:
            station_id: The station.
            statuses: Each station's counts.

        Returns:
            Whether it is critical.
        """
        status = statuses[station_id]
        around = [statuses[n] for n in self._neighbours[station_id] if n in statuses]
        if status.bikes_available == 0:
            return all(s.bikes_available == 0 for s in around)
        if status.docks_available == 0:
            return all(s.docks_available == 0 for s in around)
        return False

    def _short(self, status: StationStatus) -> bool:
        """Whether a station is unbalanced.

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
        """Rank stations, lowest first.

        Args:
            status: Its counts.

        Returns:
            The smaller of its bikes and docks.
        """
        return min(status.bikes_available, status.docks_available)

    @staticmethod
    def _imbalance(status: StationStatus) -> int:
        """How far a station is from half of its bikes plus docks.

        Args:
            status: Its counts.

        Returns:
            The gap in bikes.
        """
        return abs(status.bikes_available - (status.bikes_available + status.docks_available) // 2)
