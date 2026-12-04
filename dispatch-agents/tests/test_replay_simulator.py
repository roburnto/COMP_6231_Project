"""Tests for ReplaySimulator with scripted policies."""

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.replay_input import ReplayInput
from bixi_dispatch_agents.domain.station_event import ARRIVAL, DEPARTURE, StationEvent
from bixi_dispatch_agents.services.no_dispatch_policy import NoDispatchPolicy
from bixi_dispatch_agents.services.replay_simulator import ReplaySimulator
from bixi_dispatch_agents.services.truck_router import TruckRouter

START = datetime(2026, 8, 12, 10, tzinfo=UTC)
STATIONS = (
    Station("a", "A", "Ville-Marie", 45.50, -73.57),
    Station("b", "B", "Ville-Marie", 45.51, -73.57),
)


class ScriptedPolicy:
    """Plans the given moves once, at the first cycle, and records what it saw.

    Attributes:
        name: "scripted".
        seen: The statuses and free trucks of each cycle.
    """

    name = "scripted"

    def __init__(self, moves: list[PlannedMove]) -> None:
        """Initialize the policy.

        Args:
            moves: Moves to plan at the first cycle.
        """
        self._moves = moves
        self.seen: list[tuple[dict[str, StationStatus], dict[str, int]]] = []

    def plan(
        self,
        now: datetime,
        statuses: Mapping[str, StationStatus],
        free_trucks: Mapping[str, int],
    ) -> list[PlannedMove]:
        """Return the moves once.

        Args:
            now: Time of the cycle.
            statuses: Each station's counts.
            free_trucks: Free trucks by zone.

        Returns:
            The scripted moves at the first cycle, then none.
        """
        self.seen.append((dict(statuses), dict(free_trucks)))
        moves, self._moves = self._moves, []
        return moves


def _replay(
    start: dict[str, tuple[int, int]], events: list[StationEvent], minutes: int
) -> ReplayInput:
    """Build a replay of the two stations.

    Args:
        start: Bikes and docks by station.
        events: Trip events.
        minutes: Length of the window.

    Returns:
        The replay.
    """
    return ReplayInput(
        start_at=START,
        minutes=minutes,
        stations=STATIONS,
        start=start,
        from_snapshot=frozenset(start),
        events=tuple(events),
        skipped_events=0,
        forecasts={},
        forecast_sources={},
    )


def _simulator(
    trucks: int = 1,
    handling: int = 2,
    moves_per_truck: int = 1,
    zone_of: dict[str, str] | None = None,
    cycle: int = 5,
    speed: int = 60,
) -> ReplaySimulator:
    """Build a simulator with every station in one zone and a slow truck.

    Args:
        trucks: Trucks in the zone.
        handling: Handling minutes per move.
        moves_per_truck: Moves one truck may chain per cycle.
        zone_of: Zone of each station, or None for stations a and b in zone z.
        cycle: Minutes between two plans.
        speed: Truck speed in km/h.

    Returns:
        The simulator.
    """
    router = TruckRouter(20, moves_per_truck, 60, handling, speed)
    return ReplaySimulator(zone_of or {"a": "z", "b": "z"}, trucks, cycle, router, 20)


def test_trips_fail_at_empty_or_full_stations_and_minutes_are_counted() -> None:
    """A rental from an empty station and a return to a full one fail and are counted.

    The failed return's rider docks at the nearest station with a free dock, here a.
    """
    replay = _replay(
        {"a": (1, 1), "b": (0, 2)},
        [
            StationEvent(0, "a", DEPARTURE),
            StationEvent(1, "a", DEPARTURE),
            StationEvent(1, "b", ARRIVAL),
            StationEvent(1, "b", ARRIVAL),
            StationEvent(2, "b", ARRIVAL),
        ],
        minutes=3,
    )

    result = _simulator().run(replay, NoDispatchPolicy())

    assert (result.failed_rentals, result.failed_returns, result.redirected_returns) == (1, 1, 1)
    assert result.empty_series == (2, 1, 0)
    assert result.full_series == (0, 1, 1)
    assert (result.empty_minutes, result.full_minutes) == (3, 2)


def test_returns_are_applied_before_rentals_in_the_same_minute() -> None:
    """A bike returned in a minute can be rented in that minute."""
    replay = _replay(
        {"a": (0, 2), "b": (1, 1)},
        [StationEvent(0, "a", DEPARTURE), StationEvent(0, "a", ARRIVAL)],
        minutes=1,
    )

    assert _simulator().run(replay, NoDispatchPolicy()).failed_rentals == 0


def test_a_move_lands_after_its_travel_time_and_frees_the_truck() -> None:
    """A move of 1,113 m at 60 km/h with 2 minutes of handling loads at 1 and lands at 4."""
    move = PlannedMove("b", "a", 3, 1113, "test")
    policy = ScriptedPolicy([move, PlannedMove("b", "a", 1, 1113, "no truck")])
    replay = _replay({"a": (0, 5), "b": (5, 0)}, [], minutes=6)

    result = _simulator().run(replay, policy)

    assert result.empty_series == (1, 1, 1, 1, 0, 0)
    # b stops being full when the truck loads its bikes, three minutes before they land.
    assert result.full_series == (1, 0, 0, 0, 0, 0)
    assert (result.moves, result.bikes_moved, result.dropped_moves) == (1, 3, 1)
    # At the second cycle, the move had landed and the truck was free again.
    assert policy.seen[1][1] == {"z": 1}


def test_policies_see_moves_on_their_way_and_landing_is_capped() -> None:
    """The next cycle sees the move as done, and a landing carries only what is there."""
    move = PlannedMove("b", "a", 4, 0, "test")
    policy = ScriptedPolicy([move])
    replay = _replay(
        {"a": (0, 5), "b": (2, 3)},
        [StationEvent(0, "b", DEPARTURE)],
        minutes=6,
    )

    result = _simulator(1, 3, cycle=1, speed=20).run(replay, policy)

    # One cycle later the truck has loaded the one bike left after a rental, so the policy
    # sees that bike as delivered, not the four planned.
    statuses = policy.seen[1][0]
    assert (statuses["a"].bikes_available, statuses["b"].bikes_available) == (1, 0)
    assert result.bikes_moved == 1


def test_bikes_leave_the_origin_when_the_truck_loads() -> None:
    """A rental after loading fails at the origin, since its bikes are on the truck."""
    move = PlannedMove("b", "a", 2, 1113, "test")
    policy = ScriptedPolicy([move])
    replay = _replay({"a": (0, 5), "b": (2, 3)}, [StationEvent(2, "b", DEPARTURE)], minutes=6)

    result = _simulator().run(replay, policy)

    # Loaded at minute 1, so b is empty from then on and the rental at minute 2 fails.
    assert result.failed_rentals == 1
    assert result.empty_series[:2] == (1, 2)
    assert (result.bikes_moved, result.returned_bikes) == (2, 0)


def test_bikes_with_no_free_dock_go_back_to_the_origin() -> None:
    """Bikes that find the destination full ride back on the same truck, which stays busy."""
    move = PlannedMove("b", "a", 3, 1113, "test")
    policy = ScriptedPolicy([move])
    arrivals = [StationEvent(2, "a", ARRIVAL) for _ in range(4)]
    replay = _replay({"a": (0, 5), "b": (3, 2)}, arrivals, minutes=11)

    result = _simulator().run(replay, policy)

    # Four riders took four of a's five docks while the truck drove, so one bike fits. The
    # other two ride 2 minutes back and unload 1 minute later, at minute 7.
    assert (result.bikes_moved, result.returned_bikes, result.stranded_bikes) == (1, 2, 0)
    assert result.to_dict()["returned_bikes"] == 2
    # At the cycle of minute 5 the truck is still on its way back, so none is free.
    assert policy.seen[1][1] == {"z": 0}
    # By minute 10 b has its two bikes back, and a holds its five.
    statuses = policy.seen[2][0]
    assert (statuses["a"].bikes_available, statuses["b"].bikes_available) == (5, 2)


def test_bikes_are_stranded_not_lost_when_both_stations_are_full() -> None:
    """With no dock at either end, the bikes stay on the truck and every bike is counted."""
    move = PlannedMove("b", "a", 3, 1113, "test")
    policy = ScriptedPolicy([move])
    # a fills up while the truck drives there, and b fills up before it comes back.
    events = [StationEvent(2, "a", ARRIVAL) for _ in range(5)]
    events += [StationEvent(5, "b", ARRIVAL) for _ in range(5)]
    replay = _replay({"a": (0, 5), "b": (3, 2)}, events, minutes=11)

    result = _simulator().run(replay, policy)

    assert (result.bikes_moved, result.returned_bikes, result.stranded_bikes) == (0, 0, 3)
    statuses = policy.seen[2][0]
    on_stations = statuses["a"].bikes_available + statuses["b"].bikes_available
    arrived = len(events) - result.failed_returns
    # Bikes at the start, plus the riders' bikes docked, equal bikes docked plus stranded.
    assert 3 + arrived == on_stations + result.stranded_bikes
    # The truck is free again once it has given up at the origin.
    assert policy.seen[2][1] == {"z": 1}


def test_a_move_without_handling_loads_before_the_minutes_trips() -> None:
    """With no handling time, the truck loads in the minute it leaves, before any rental."""
    move = PlannedMove("b", "a", 1, 0, "test")
    policy = ScriptedPolicy([move])
    replay = _replay({"a": (0, 5), "b": (1, 4)}, [StationEvent(0, "b", DEPARTURE)], minutes=3)

    result = _simulator(handling=0).run(replay, policy)

    assert (result.failed_rentals, result.bikes_moved) == (1, 1)


def test_a_truck_drives_empty_from_its_last_drop_to_its_next_pickup() -> None:
    """The second move waits for the truck to drive back from a to b, 1,113 m at 60 km/h."""

    class TwoCycles(ScriptedPolicy):
        """Plans one move at each of the first two cycles."""

        def __init__(self) -> None:
            """Initialize with one move per cycle."""
            super().__init__([])
            self._queue = [PlannedMove("b", "a", 1, 1113, "first")] * 2

        def plan(self, now, statuses, free_trucks):  # noqa: D102, ANN001, ANN201
            return [self._queue.pop()] if self._queue and free_trucks["z"] else []

    replay = _replay({"a": (0, 5), "b": (5, 0)}, [], minutes=12)

    result = _simulator().run(replay, TwoCycles())

    # The first move lands at 4. The second, planned at 5, drives 2 minutes back to b first.
    assert result.empty_drive_minutes == 2
    assert (result.moves, result.bikes_moved) == (2, 2)
    assert result.empty_series == (1,) * 4 + (0,) * 8


def test_a_failed_rental_drops_that_trips_return() -> None:
    """A rider who found no bike never returns one, so no bike appears from nowhere."""
    replay = _replay(
        {"a": (0, 5), "b": (0, 5)},
        [StationEvent(1, "a", DEPARTURE, "t1"), StationEvent(3, "b", ARRIVAL, "t1")],
        minutes=5,
    )

    result = _simulator().run(replay, NoDispatchPolicy())

    assert (result.failed_rentals, result.cancelled_returns) == (1, 1)
    # Both stations stay empty: the return of the failed trip was not applied.
    assert result.empty_series == (2, 2, 2, 2, 2)


def test_a_failed_return_docks_at_the_nearest_station_with_a_free_dock() -> None:
    """A rider at a full station rides on to the nearest free dock, so the bike is kept."""
    replay = _replay({"a": (5, 0), "b": (0, 5)}, [StationEvent(1, "a", ARRIVAL, "t1")], minutes=3)

    result = _simulator().run(replay, NoDispatchPolicy())

    assert (result.failed_returns, result.redirected_returns, result.lost_returns) == (1, 1, 0)
    # b got the bike, so it is no longer empty from minute 1.
    assert result.empty_series == (1, 0, 0)


def test_a_return_waits_for_its_own_rental_in_the_same_minute() -> None:
    """A trip under a minute rents before it returns, even though returns go first."""
    events = [StationEvent(0, "a", ARRIVAL, "t1"), StationEvent(0, "a", DEPARTURE, "t1")]
    replay = _replay({"a": (0, 5), "b": (1, 4)}, events, minutes=1)

    result = _simulator().run(replay, NoDispatchPolicy())

    # a had no bike, so the rental failed and its return was dropped.
    assert (result.failed_rentals, result.cancelled_returns) == (1, 1)


def test_bikes_on_stations_trucks_and_riders_stay_constant() -> None:
    """Over a busy window with failures and a truck move, no bike appears or disappears."""
    move = PlannedMove("b", "a", 3, 1113, "test")
    policy = ScriptedPolicy([move])
    events = []
    # Six riders from b to a, more than b has, and four from a to b once a is full.
    for i in range(6):
        events += [
            StationEvent(1, "b", DEPARTURE, f"ba{i}"),
            StationEvent(3, "a", ARRIVAL, f"ba{i}"),
        ]
    for i in range(4):
        events += [
            StationEvent(6, "a", DEPARTURE, f"ab{i}"),
            StationEvent(7, "b", ARRIVAL, f"ab{i}"),
        ]
    replay = _replay({"a": (3, 1), "b": (4, 2)}, events, minutes=11)

    result = _simulator().run(replay, policy)

    # Every trip starts and ends inside the window, and no truck is on its way at minute 10.
    statuses = policy.seen[2][0]
    on_stations = sum(status.bikes_available for status in statuses.values())
    assert on_stations + result.stranded_bikes + result.lost_returns == 7
    assert result.failed_rentals > 0 and result.failed_returns > 0


def test_an_awarded_move_listed_first_gets_the_zones_only_truck() -> None:
    """A traded move ahead of an own move runs, and the counters tell trades apart."""
    traded = PlannedMove("a", "b", 3, 1000, "Contract net", move_id=uuid.uuid4())
    own = PlannedMove("a", "b", 2, 1000, "Own")
    replay = _replay({"a": (10, 10), "b": (0, 20)}, [], 30)

    first = _simulator(trucks=1).run(replay, ScriptedPolicy([traded, own]))
    last = _simulator(trucks=1).run(replay, ScriptedPolicy([own, traded]))

    assert (first.traded_moves, first.dropped_trades, first.bikes_moved) == (1, 0, 3)
    assert (last.traded_moves, last.dropped_trades, last.bikes_moved) == (0, 1, 2)
    assert first.dropped_moves == last.dropped_moves == 1


def test_a_chained_route_fills_up_then_serves_two_stations() -> None:
    """One truck loads at two stations and unloads at two others within one route."""
    stations = (
        Station("a", "A", "Ville-Marie", 45.500, -73.57),
        Station("b", "B", "Ville-Marie", 45.501, -73.57),
        Station("c", "C", "Ville-Marie", 45.502, -73.57),
        Station("d", "D", "Ville-Marie", 45.503, -73.57),
    )
    replay = ReplayInput(
        start_at=START,
        minutes=60,
        stations=stations,
        start={"a": (25, 5), "b": (10, 10), "c": (0, 20), "d": (0, 20)},
        from_snapshot=frozenset("abcd"),
        events=(),
        skipped_events=0,
        forecasts={},
        forecast_sources={},
    )
    moves = [
        PlannedMove("a", "c", 10, 222, "fill c"),
        PlannedMove("a", "d", 10, 334, "fill d"),
    ]
    zone_of = {s.station_id: "z" for s in stations}

    chained = _simulator(1, 2, moves_per_truck=3, zone_of=zone_of).run(
        replay, ScriptedPolicy(moves)
    )
    single = _simulator(1, 2, zone_of=zone_of).run(replay, ScriptedPolicy(moves))

    assert (chained.moves, chained.bikes_moved, chained.chained_routes) == (2, 20, 1)
    assert chained.dropped_moves == 0
    assert (single.moves, single.bikes_moved, single.dropped_moves) == (1, 10, 1)


def test_policies_see_one_slot_per_move_a_truck_may_chain() -> None:
    """Free trucks are offered as truck trips: trucks times the moves each may chain."""
    policy = ScriptedPolicy([])
    replay = _replay({"a": (10, 10), "b": (10, 10)}, [], 5)

    _simulator(2, moves_per_truck=3).run(replay, policy)

    assert policy.seen[0][1] == {"z": 6}
