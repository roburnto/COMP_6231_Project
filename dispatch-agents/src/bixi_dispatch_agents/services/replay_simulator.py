"""Replaying a window of real trips minute by minute under one dispatch policy."""

import math
from collections import defaultdict
from collections.abc import Mapping
from datetime import timedelta

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.policy_result import PolicyResult
from bixi_dispatch_agents.domain.replay_input import ReplayInput
from bixi_dispatch_agents.domain.station_event import ARRIVAL, StationEvent
from bixi_dispatch_agents.domain.truck_trip import TruckTrip
from bixi_dispatch_agents.ports.dispatch_policy import DispatchPolicy
from bixi_dispatch_agents.services.move_planner import MovePlanner


class ReplaySimulator:
    """Applies trips and truck moves to station counts, and counts empty and full minutes.

    Each minute, moves that reach their destination unload, trucks due at their origin load, the
    policy is asked for moves at the start of each cycle, then the minute's trips are applied,
    returns first, except a return whose own rental is in the same minute. A rental from an
    empty station fails, and that trip's return is dropped too, since the bike never left. A
    return to a full station fails, and the rider docks at the nearest station with a free dock,
    at once, with no distance limit, so no bike is created or lost by a failed trip. Every
    policy gets the same trucks: each zone has a fixed number, a move needs a free truck of its
    origin's zone, and the truck is busy until the move lands. The nearest free truck takes a
    move. It first drives empty from where it last unloaded (no drive for its first move), loads
    at the origin after half the handling time, taking what the planned bikes and the origin's
    bikes allow at that moment, drives the distance at truck speed, and unloads after the other
    half, leaving what the destination's docks allow. Bikes that find no free dock stay on the
    truck, which drives them back to the origin and unloads them there, busy until then. Any
    that find no dock there either stay on the truck and are counted as stranded, so no bike is
    lost. Stranded bikes are never unloaded later, and the truck takes its next move as if it
    were empty. Distances are straight lines.
    """

    def __init__(
        self,
        zone_of: Mapping[str, str],
        trucks_per_zone: int,
        cycle_minutes: int,
        handling_minutes: int,
        truck_speed_kmh: float,
    ) -> None:
        """Initialize the simulator.

        Args:
            zone_of: Zone of each station by ID.
            trucks_per_zone: Trucks each zone has.
            cycle_minutes: Minutes between two requests to the policy.
            handling_minutes: Minutes to load and unload a move, on top of driving.
            truck_speed_kmh: Average driving speed.
        """
        self._zone_of = dict(zone_of)
        self._trucks = trucks_per_zone
        self._cycle = cycle_minutes
        self._handling = handling_minutes
        self._metres_per_minute = truck_speed_kmh * 1000 / 60

    def run(self, replay: ReplayInput, policy: DispatchPolicy) -> PolicyResult:
        """Replay the window under one policy.

        Args:
            replay: Stations, starting counts and trips.
            policy: Chooses the moves.

        Returns:
            The policy's totals and per-minute counts.
        """
        counts = {station_id: list(start) for station_id, start in replay.start.items()}
        events = defaultdict(list)
        for event in replay.events:
            events[event.minute].append(event)
        in_flight: list[TruckTrip] = []
        by_id = {station.station_id: station for station in replay.stations}
        # Where each zone's trucks last unloaded, or None before their first move.
        trucks = {zone: [None] * self._trucks for zone in sorted(set(self._zone_of.values()))}
        busy: set[tuple[str, int]] = set()
        empty_drive = 0
        empty_series: list[int] = []
        full_series: list[int] = []
        failed_rentals = failed_returns = moves = bikes_moved = dropped = returned = stranded = 0
        cancelled = redirected = lost = traded = dropped_trades = 0
        # Trips whose rental failed, so their return never happens.
        no_bike: set[str] = set()
        nearest: dict[str, list[str]] = {}
        for minute in range(replay.minutes):
            landing = [flight for flight in in_flight if flight.lands_at <= minute]
            in_flight = [flight for flight in in_flight if flight.lands_at > minute]
            for flight in landing:
                carried = flight.carried or 0
                destination = counts[flight.move.to_station_id]
                delivered = min(carried, destination[1])
                destination[0] += delivered
                destination[1] -= delivered
                leftover = carried - delivered
                if flight.returning:
                    returned += delivered
                    # No dock at either end: the bikes stay on the truck, counted, never lost.
                    stranded += leftover
                elif leftover > 0:
                    # The truck stays busy and drives the bikes back to the origin.
                    in_flight.append(self._return_trip(flight, minute, leftover))
                if not flight.returning and delivered > 0:
                    moves += 1
                    bikes_moved += delivered
                    # Only contract-net awards carry a move ID in a replay.
                    traded += flight.move.move_id is not None
                if flight.returning or leftover == 0:
                    busy.discard((flight.zone, flight.truck))
                    trucks[flight.zone][flight.truck] = flight.move.to_station_id
            self._load(counts, in_flight, minute)
            if minute % self._cycle == 0:
                now = replay.start_at + timedelta(minutes=minute)
                free = {
                    zone: sum(1 for i in range(self._trucks) if (zone, i) not in busy)
                    for zone in trucks
                }
                planned = policy.plan(now, self._view(counts, in_flight), free)
                for move in planned:
                    zone = self._zone_of.get(move.from_station_id)
                    if zone is None or move.to_station_id not in counts or free[zone] <= 0:
                        dropped += 1
                        dropped_trades += move.move_id is not None
                        continue
                    free[zone] -= 1
                    truck, drive = self._nearest_truck(
                        trucks[zone],
                        [i for i in range(self._trucks) if (zone, i) not in busy],
                        by_id,
                        move.from_station_id,
                    )
                    busy.add((zone, truck))
                    empty_drive += drive
                    in_flight.append(
                        TruckTrip(
                            loads_at=minute + drive + self._handling // 2,
                            lands_at=minute + drive + self._travel_minutes(move),
                            zone=zone,
                            move=move,
                            truck=truck,
                        )
                    )
                # A move with no loading time takes its bikes before this minute's trips.
                self._load(counts, in_flight, minute)
            for event in self._in_order(events.get(minute, ())):
                bikes_docks = counts.get(event.station_id)
                if bikes_docks is None:
                    continue
                if event.direction == ARRIVAL:
                    if event.trip_id is not None and event.trip_id in no_bike:
                        cancelled += 1
                    elif bikes_docks[1] > 0:
                        bikes_docks[0] += 1
                        bikes_docks[1] -= 1
                    else:
                        failed_returns += 1
                        other = self._nearest_free_dock(event.station_id, counts, by_id, nearest)
                        if other is None:
                            lost += 1
                        else:
                            counts[other][0] += 1
                            counts[other][1] -= 1
                            redirected += 1
                elif bikes_docks[0] > 0:
                    bikes_docks[0] -= 1
                    bikes_docks[1] += 1
                else:
                    failed_rentals += 1
                    if event.trip_id is not None:
                        no_bike.add(event.trip_id)
            empty_series.append(sum(1 for bikes, _ in counts.values() if bikes == 0))
            full_series.append(sum(1 for _, docks in counts.values() if docks == 0))
        return PolicyResult(
            policy=policy.name,
            empty_minutes=sum(empty_series),
            full_minutes=sum(full_series),
            failed_rentals=failed_rentals,
            failed_returns=failed_returns,
            moves=moves,
            bikes_moved=bikes_moved,
            dropped_moves=dropped,
            empty_series=tuple(empty_series),
            full_series=tuple(full_series),
            returned_bikes=returned,
            stranded_bikes=stranded,
            empty_drive_minutes=empty_drive,
            cancelled_returns=cancelled,
            redirected_returns=redirected,
            lost_returns=lost,
            traded_moves=traded,
            dropped_trades=dropped_trades,
        )

    @staticmethod
    def _in_order(events: list[StationEvent] | tuple[()]) -> list[StationEvent]:
        """Order one minute's trip events: returns first, rentals, then same-minute returns.

        Args:
            events: The minute's events.

        Returns:
            Returns before rentals, so docks free up first, except a return whose own rental
            is in the same minute, which comes after it.
        """
        renting = {e.trip_id for e in events if e.direction != ARRIVAL and e.trip_id is not None}

        def rank(event: StationEvent) -> int:
            if event.direction != ARRIVAL:
                return 1
            return 2 if event.trip_id in renting else 0

        return sorted(events, key=rank)

    @staticmethod
    def _nearest_free_dock(
        station_id: str,
        counts: Mapping[str, list[int]],
        by_id: Mapping[str, Station],
        nearest: dict[str, list[str]],
    ) -> str | None:
        """Find the nearest station with a free dock, for a rider whose station is full.

        Args:
            station_id: The full station.
            counts: Bikes and docks of each station.
            by_id: Stations by ID, with coordinates.
            nearest: Other stations by distance from each station, filled in as needed.

        Returns:
            The nearest station with a free dock, or None if none has one.
        """
        if station_id not in nearest:
            here = by_id.get(station_id)
            others = [
                s for s in by_id.values() if s.station_id != station_id and s.station_id in counts
            ]
            if here is not None:
                others.sort(key=lambda s: MovePlanner.distance_m(here, s))
            nearest[station_id] = [s.station_id for s in others]
        for other in nearest[station_id]:
            if counts[other][1] > 0:
                return other
        return None

    def _nearest_truck(
        self,
        positions: list[str | None],
        free: list[int],
        by_id: Mapping[str, Station],
        origin_id: str,
    ) -> tuple[int, int]:
        """Pick the free truck nearest a move's origin.

        Args:
            positions: Where each of the zone's trucks last unloaded, or None.
            free: Indexes of the zone's free trucks, at least one.
            by_id: Stations by ID, with coordinates.
            origin_id: The move's origin.

        Returns:
            The truck's index and its empty drive to the origin, in whole minutes.
        """
        best: tuple[int, int] | None = None
        for index in free:
            position = positions[index]
            if position is None or position not in by_id or origin_id not in by_id:
                minutes = 0
            else:
                metres = MovePlanner.distance_m(by_id[position], by_id[origin_id])
                minutes = math.ceil(metres / self._metres_per_minute)
            if best is None or minutes < best[1]:
                best = (index, minutes)
        assert best is not None
        return best

    def _travel_minutes(self, move: PlannedMove) -> int:
        """Time from dispatching a move to its landing.

        Args:
            move: The move.

        Returns:
            Whole minutes, at least one.
        """
        return max(1, self._handling + math.ceil(move.distance_m / self._metres_per_minute))

    @staticmethod
    def _load(counts: Mapping[str, list[int]], in_flight: list[TruckTrip], minute: int) -> None:
        """Load the trucks due at their origin, as far as the origin's bikes allow.

        Args:
            counts: Bikes and docks of each station, changed in place.
            in_flight: Moves dispatched but not landed, changed in place.
            minute: The current minute.
        """
        for flight in in_flight:
            if flight.carried is None and flight.loads_at <= minute:
                origin = counts[flight.move.from_station_id]
                flight.carried = max(0, min(flight.move.bikes, origin[0]))
                origin[0] -= flight.carried
                origin[1] += flight.carried

    def _return_trip(self, flight: TruckTrip, minute: int, leftover: int) -> TruckTrip:
        """Send a truck back to its origin with the bikes the destination had no dock for.

        Args:
            flight: The move that just landed.
            minute: The current minute.
            leftover: Bikes still on board.

        Returns:
            The trip back, already loaded, landing after the drive and the unloading.
        """
        move = flight.move
        drive = math.ceil(move.distance_m / self._metres_per_minute)
        unload = self._handling - self._handling // 2
        return TruckTrip(
            loads_at=minute,
            lands_at=minute + max(1, drive + unload),
            zone=flight.zone,
            move=PlannedMove(
                from_station_id=move.to_station_id,
                to_station_id=move.from_station_id,
                bikes=leftover,
                distance_m=move.distance_m,
                reason="Return: no free dock at the destination",
            ),
            truck=flight.truck,
            carried=leftover,
            returning=True,
        )

    @staticmethod
    def _view(
        counts: Mapping[str, list[int]], in_flight: list[TruckTrip]
    ) -> dict[str, StationStatus]:
        """Show the policy each station as it will be once the moves on their way land.

        Args:
            counts: Bikes and docks of each station.
            in_flight: Moves dispatched but not landed.

        Returns:
            Each station's counts as an in-service status.
        """
        shift: defaultdict[str, int] = defaultdict(int)
        for flight in in_flight:
            if flight.carried is None:
                shift[flight.move.from_station_id] -= flight.move.bikes
                shift[flight.move.to_station_id] += flight.move.bikes
            else:
                shift[flight.move.to_station_id] += flight.carried
        statuses = {}
        for station_id, (bikes, docks) in counts.items():
            total = bikes + docks
            expected = min(total, max(0, bikes + shift[station_id]))
            statuses[station_id] = StationStatus(expected, total - expected, True, True, True, None)
        return statuses
