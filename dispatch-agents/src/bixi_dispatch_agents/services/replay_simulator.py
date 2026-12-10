"""Replaying a window of real trips minute by minute under one dispatch policy."""

from collections import Counter, defaultdict
from collections.abc import Mapping
from datetime import datetime, timedelta

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.policy_result import PolicyResult
from bixi_dispatch_agents.domain.replay_input import ReplayInput
from bixi_dispatch_agents.domain.route_stop import RouteStop
from bixi_dispatch_agents.domain.station_event import ARRIVAL, StationEvent
from bixi_dispatch_agents.domain.truck_run import TruckRun
from bixi_dispatch_agents.ports.dispatch_policy import DispatchPolicy
from bixi_dispatch_agents.services.move_planner import MovePlanner
from bixi_dispatch_agents.services.truck_router import TruckRouter


class ReplaySimulator:
    """Applies trips and truck routes to station counts, and counts empty and full minutes.

    Each minute, trucks due to unload at a stop unload, trucks due to load at a stop load, the
    policy is asked for moves at the start of each cycle, then the minute's trips are applied,
    returns first, except a return whose own rental is in the same minute. A rental from an
    empty station fails, and that trip's return is dropped too, since the bike never left. A
    return to a full station fails, and the rider docks at the nearest station with a free dock,
    at once, with no distance limit, so no bike is created or lost by a failed trip.

    Every policy gets the same trucks and the same router, the one the live agents use: each
    zone has a fixed number of trucks, each cycle the policy may plan as many moves as the
    zone's free trucks times the moves a truck may chain, and the router gives the moves to the
    free trucks of each move's origin zone. A move the router cannot fit is dropped. A truck is
    busy until its route ends. It first drives empty from where it last stopped (no drive for
    its first route), then at each stop spends half the handling time before loading, taking
    what the planned bikes, the stop's bikes and the truck's free room allow, or the other
    half before unloading, leaving what the planned bikes, the bikes on board and the stop's
    free docks allow, and drives on at truck speed. Bikes still on board after the last stop
    go back to the latest pickup and are unloaded there, the truck busy until then. Any that
    find no dock there either stay on the truck and are counted as stranded, so no bike is
    lost. Stranded bikes are never unloaded later, and the truck takes its next route as if it
    were empty. Distances are straight lines.

    A policy that lends trucks between zones (one with loans_now) moves each lent truck from
    its zone to the borrower's for as long as the loan holds, so the total fleet never grows.
    """

    def __init__(
        self,
        zone_of: Mapping[str, str],
        trucks_per_zone: int,
        cycle_minutes: int,
        router: TruckRouter,
        truck_capacity: int,
    ) -> None:
        """Initialize the simulator.

        Args:
            zone_of: Zone of each station by ID.
            trucks_per_zone: Trucks each zone has.
            cycle_minutes: Minutes between two requests to the policy.
            router: Turns each zone's moves into routes, and times them.
            truck_capacity: Bikes one truck holds at once.
        """
        self._zone_of = dict(zone_of)
        self._trucks = trucks_per_zone
        self._cycle = cycle_minutes
        self._router = router
        self._capacity = truck_capacity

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
        runs: list[TruckRun] = []
        by_id = {station.station_id: station for station in replay.stations}
        # Where each zone's trucks last stopped, or None before their first route.
        trucks = {zone: [None] * self._trucks for zone in sorted(set(self._zone_of.values()))}
        busy: set[tuple[str, int]] = set()
        tally: Counter[str] = Counter()
        empty_series: list[int] = []
        full_series: list[int] = []
        failed_rentals = failed_returns = 0
        cancelled = redirected = lost = 0
        # Trips whose rental failed, so their return never happens.
        no_bike: set[str] = set()
        nearest: dict[str, list[str]] = {}
        for minute in range(replay.minutes):
            for run in [r for r in runs if self._due(r, minute, pickup=False)]:
                while self._due(run, minute, pickup=False):
                    self._unload(run, minute, counts, by_id, tally)
                if run.done and not (run.onboard and not run.returning):
                    runs.remove(run)
                    busy.discard((run.zone, run.truck))
                    trucks[run.zone][run.truck] = run.stops[-1].station_id
                elif run.done:
                    self._send_back(run, minute, by_id)
                    # The trip back loads and unloads after every run already on its way.
                    runs.remove(run)
                    runs.append(run)
            self._load(counts, runs, minute, by_id)
            if minute % self._cycle == 0:
                now = replay.start_at + timedelta(minutes=minute)
                owned = self._owned(policy, now, trucks)
                # Each zone's free trucks, by home zone and index, with where each last stopped.
                free = {
                    zone: [
                        (home, i, trucks[home][i])
                        for home, i in owned[zone]
                        if (home, i) not in busy
                    ]
                    for zone in trucks
                }
                slots = {zone: len(f) * self._router.moves_per_truck for zone, f in free.items()}
                planned = policy.plan(now, self._view(counts, runs), slots)
                by_zone: dict[str, list[PlannedMove]] = defaultdict(list)
                order = {id(move): index for index, move in enumerate(planned)}
                started: list[tuple[int, TruckRun]] = []
                for move in planned:
                    zone = self._zone_of.get(move.from_station_id)
                    if zone is None or move.to_station_id not in counts:
                        self._drop(move, tally)
                    else:
                        by_zone[zone].append(move)
                for zone, moves in by_zone.items():
                    # The router numbers the zone's free trucks, borrowed ones included, from 0.
                    local = free.get(zone, [])
                    routes, left = self._router.route(
                        moves, [(k, pos) for k, (_, _, pos) in enumerate(local)], by_id
                    )
                    for move in left:
                        self._drop(move, tally)
                    for route in routes:
                        home, index, _ = local[route.truck]
                        busy.add((home, index))
                        tally["empty_drive"] += route.drive_minutes
                        tally["chained"] += len(route.stops) > 2
                        first = route.stops[0]
                        run = TruckRun(
                            zone=home,
                            truck=index,
                            stops=route.stops,
                            next_stop=0,
                            next_at=minute + route.drive_minutes + self._router.before(first),
                        )
                        started.append((order[id(first.move)], run))
                # Routes start in the order the policy listed their first moves.
                runs.extend(run for _, run in sorted(started, key=lambda pair: pair[0]))
                # A route with no loading time takes its bikes before this minute's trips.
                self._load(counts, runs, minute, by_id)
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
            moves=tally["moves"],
            bikes_moved=tally["bikes_moved"],
            dropped_moves=tally["dropped"],
            empty_series=tuple(empty_series),
            full_series=tuple(full_series),
            returned_bikes=tally["returned"],
            stranded_bikes=tally["stranded"],
            empty_drive_minutes=tally["empty_drive"],
            cancelled_returns=cancelled,
            redirected_returns=redirected,
            lost_returns=lost,
            traded_moves=tally["traded"],
            dropped_trades=tally["dropped_trades"],
            chained_routes=tally["chained"],
        )

    def _owned(
        self, policy: DispatchPolicy, now: datetime, trucks: Mapping[str, list[str | None]]
    ) -> dict[str, list[tuple[str, int]]]:
        """Which trucks each zone uses this cycle, after the policy's loans.

        A loan of slot s takes the lender's truck counted from its last, so a lender keeps its
        first trucks. A lent truck still on its own zone's route joins the borrower once free.

        Args:
            policy: The policy, which may lend trucks between zones.
            now: UTC time of the cycle.
            trucks: Each zone's trucks, by home zone.

        Returns:
            Each zone's trucks, as home zone and index.
        """
        owned = {zone: [(zone, i) for i in range(self._trucks)] for zone in trucks}
        loans_now = getattr(policy, "loans_now", None)
        if loans_now is None:
            return owned
        for loan in sorted(loans_now(now), key=lambda loan: (loan.lender, loan.slot)):
            truck = (loan.lender, self._trucks - 1 - loan.slot)
            if loan.borrower not in owned or truck not in owned.get(loan.lender, []):
                continue
            owned[loan.lender].remove(truck)
            owned[loan.borrower].append(truck)
        return owned

    @staticmethod
    def _due(run: TruckRun, minute: int, pickup: bool) -> bool:
        """Whether a run's next stop is of the given kind and due by this minute.

        Args:
            run: A route on its way.
            minute: The current minute.
            pickup: True for a loading stop, False for an unloading one.

        Returns:
            True if the stop should happen now.
        """
        return not run.done and run.next_at <= minute and run.stops[run.next_stop].pickup == pickup

    @staticmethod
    def _drop(move: PlannedMove, tally: Counter[str]) -> None:
        """Count a move that got no truck.

        Args:
            move: The move.
            tally: Running totals, changed in place.
        """
        tally["dropped"] += 1
        # Only contract-net awards carry a move ID in a replay.
        tally["dropped_trades"] += move.move_id is not None

    def _unload(
        self,
        run: TruckRun,
        minute: int,
        counts: Mapping[str, list[int]],
        by_id: Mapping[str, Station],
        tally: Counter[str],
    ) -> None:
        """Unload at a run's next stop, then time the stop after it.

        Args:
            run: A route whose next stop is an unloading stop due now.
            minute: The current minute.
            counts: Bikes and docks of each station, changed in place.
            by_id: Stations by ID, with coordinates.
            tally: Running totals, changed in place.
        """
        stop = run.stops[run.next_stop]
        destination = counts[stop.station_id]
        want = run.onboard if run.returning else stop.move.bikes
        delivered = max(0, min(want, run.onboard, destination[1]))
        destination[0] += delivered
        destination[1] -= delivered
        run.onboard -= delivered
        if run.returning:
            tally["returned"] += delivered
            # No dock at either end: the bikes stay on the truck, counted, never lost.
            tally["stranded"] += run.onboard
            run.onboard = 0
        elif delivered > 0:
            tally["moves"] += 1
            tally["bikes_moved"] += delivered
            # Only contract-net awards carry a move ID in a replay.
            tally["traded"] += stop.move.move_id is not None
        run.next_stop += 1
        if not run.done:
            run.next_at = minute + self._router.leg_minutes(stop, run.stops[run.next_stop], by_id)

    def _load(
        self,
        counts: Mapping[str, list[int]],
        runs: list[TruckRun],
        minute: int,
        by_id: Mapping[str, Station],
    ) -> None:
        """Load the trucks due at a pickup, as far as the stop's bikes and the room allow.

        Args:
            counts: Bikes and docks of each station, changed in place.
            runs: Routes on their way, changed in place.
            minute: The current minute.
            by_id: Stations by ID, with coordinates.
        """
        for run in runs:
            while self._due(run, minute, pickup=True):
                self._load_stop(run, minute, counts, by_id)

    def _load_stop(
        self,
        run: TruckRun,
        minute: int,
        counts: Mapping[str, list[int]],
        by_id: Mapping[str, Station],
    ) -> None:
        """Load at a run's next stop, then time the stop after it.

        Args:
            run: A route whose next stop is a loading stop due now.
            minute: The current minute.
            counts: Bikes and docks of each station, changed in place.
            by_id: Stations by ID, with coordinates.
        """
        stop = run.stops[run.next_stop]
        origin = counts[stop.station_id]
        taken = max(0, min(stop.move.bikes, origin[0], self._capacity - run.onboard))
        origin[0] -= taken
        origin[1] += taken
        run.onboard += taken
        run.last_pickup = stop.station_id
        run.next_stop += 1
        run.next_at = minute + self._router.leg_minutes(stop, run.stops[run.next_stop], by_id)

    def _send_back(self, run: TruckRun, minute: int, by_id: Mapping[str, Station]) -> None:
        """Turn a finished run into a trip back to its latest pickup with the bikes left on it.

        Args:
            run: A route whose last stop is done, with bikes still on board.
            minute: The current minute.
            by_id: Stations by ID, with coordinates.
        """
        last = run.stops[-1]
        home = run.last_pickup or last.move.from_station_id
        if last.move.from_station_id == home:
            metres = last.move.distance_m
        else:
            metres = self._router.metres(last.station_id, home, by_id)
        back = RouteStop(
            PlannedMove(
                from_station_id=last.station_id,
                to_station_id=home,
                bikes=run.onboard,
                distance_m=metres,
                reason="Return: no free dock at the destination",
            ),
            pickup=False,
        )
        run.stops = (back,)
        run.next_stop = 0
        run.returning = True
        run.next_at = minute + self._router.travel_minutes(metres, back)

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

    @staticmethod
    def _view(counts: Mapping[str, list[int]], runs: list[TruckRun]) -> dict[str, StationStatus]:
        """Show the policy each station as it will be once the routes on their way finish.

        Before a route's last pickup, each remaining stop counts with its planned bikes. After
        it, the bikes on board are shared over the remaining drops in order.

        Args:
            counts: Bikes and docks of each station.
            runs: Routes on their way.

        Returns:
            Each station's counts as an in-service status.
        """
        shift: defaultdict[str, int] = defaultdict(int)
        for run in runs:
            remaining = run.stops[run.next_stop :]
            if run.returning or not any(stop.pickup for stop in remaining):
                left = run.onboard
                for stop in remaining:
                    given = left if run.returning else min(stop.move.bikes, left)
                    shift[stop.station_id] += given
                    left -= given
            else:
                for stop in remaining:
                    shift[stop.station_id] -= stop.change
        statuses = {}
        for station_id, (bikes, docks) in counts.items():
            total = bikes + docks
            expected = min(total, max(0, bikes + shift[station_id]))
            statuses[station_id] = StationStatus(expected, total - expected, True, True, True, None)
        return statuses
