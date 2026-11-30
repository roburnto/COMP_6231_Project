"""Replaying a window of real trips minute by minute under one dispatch policy."""

import math
from collections import defaultdict
from collections.abc import Mapping
from datetime import timedelta

from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.policy_result import PolicyResult
from bixi_dispatch_agents.domain.replay_input import ReplayInput
from bixi_dispatch_agents.domain.station_event import ARRIVAL
from bixi_dispatch_agents.ports.dispatch_policy import DispatchPolicy


class ReplaySimulator:
    """Applies trips and truck moves to station counts, and counts empty and full minutes.

    Each minute, moves that reach their destination land, the policy is asked for moves at
    the start of each cycle, then the minute's trips are applied, returns first. A rental
    from an empty station and a return to a full one fail, and the bike is not counted.
    Every policy gets the same trucks: each zone has a fixed number, a move needs a free truck
    of its origin's zone, and the truck is busy until the move lands, after the handling time
    plus the distance at truck speed. A landing move carries what the planned bikes, the
    origin's bikes and the destination's docks allow at that moment.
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
        in_flight: list[tuple[int, str, PlannedMove]] = []
        busy: defaultdict[str, int] = defaultdict(int)
        empty_series: list[int] = []
        full_series: list[int] = []
        failed_rentals = failed_returns = moves = bikes_moved = dropped = 0
        for minute in range(replay.minutes):
            landing = [flight for flight in in_flight if flight[0] <= minute]
            in_flight = [flight for flight in in_flight if flight[0] > minute]
            for _, zone, move in landing:
                busy[zone] -= 1
                carried = self._land(counts, move)
                if carried > 0:
                    moves += 1
                    bikes_moved += carried
            if minute % self._cycle == 0:
                now = replay.start_at + timedelta(minutes=minute)
                free = {zone: self._trucks - busy[zone] for zone in set(self._zone_of.values())}
                planned = policy.plan(now, self._view(counts, in_flight), free)
                for move in planned:
                    zone = self._zone_of.get(move.from_station_id)
                    if zone is None or move.to_station_id not in counts or free[zone] <= 0:
                        dropped += 1
                        continue
                    free[zone] -= 1
                    busy[zone] += 1
                    in_flight.append((minute + self._travel_minutes(move), zone, move))
            ordered = sorted(events.get(minute, ()), key=lambda e: e.direction != ARRIVAL)
            for event in ordered:
                bikes_docks = counts.get(event.station_id)
                if bikes_docks is None:
                    continue
                if event.direction == ARRIVAL:
                    if bikes_docks[1] > 0:
                        bikes_docks[0] += 1
                        bikes_docks[1] -= 1
                    else:
                        failed_returns += 1
                elif bikes_docks[0] > 0:
                    bikes_docks[0] -= 1
                    bikes_docks[1] += 1
                else:
                    failed_rentals += 1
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
        )

    def _travel_minutes(self, move: PlannedMove) -> int:
        """Time from dispatching a move to its landing.

        Args:
            move: The move.

        Returns:
            Whole minutes, at least one.
        """
        return max(1, self._handling + math.ceil(move.distance_m / self._metres_per_minute))

    @staticmethod
    def _land(counts: Mapping[str, list[int]], move: PlannedMove) -> int:
        """Carry a move's bikes, as far as the counts allow when the truck arrives.

        Args:
            counts: Bikes and docks of each station, changed in place.
            move: The landing move.

        Returns:
            Bikes carried.
        """
        origin = counts[move.from_station_id]
        destination = counts[move.to_station_id]
        carried = max(0, min(move.bikes, origin[0], destination[1]))
        origin[0] -= carried
        origin[1] += carried
        destination[0] += carried
        destination[1] -= carried
        return carried

    @staticmethod
    def _view(
        counts: Mapping[str, list[int]], in_flight: list[tuple[int, str, PlannedMove]]
    ) -> dict[str, StationStatus]:
        """Show the policy each station as it will be once the moves on their way land.

        Args:
            counts: Bikes and docks of each station.
            in_flight: Moves dispatched but not landed.

        Returns:
            Each station's counts as an in-service status.
        """
        shift: defaultdict[str, int] = defaultdict(int)
        for _, _, move in in_flight:
            shift[move.from_station_id] -= move.bikes
            shift[move.to_station_id] += move.bikes
        statuses = {}
        for station_id, (bikes, docks) in counts.items():
            total = bikes + docks
            expected = min(total, max(0, bikes + shift[station_id]))
            statuses[station_id] = StationStatus(expected, total - expected, True, True, True, None)
        return statuses
