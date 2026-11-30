"""Tests for ReplaySimulator with scripted policies."""

from collections.abc import Mapping
from datetime import UTC, datetime

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.replay_input import ReplayInput
from bixi_dispatch_agents.domain.station_event import ARRIVAL, DEPARTURE, StationEvent
from bixi_dispatch_agents.services.no_dispatch_policy import NoDispatchPolicy
from bixi_dispatch_agents.services.replay_simulator import ReplaySimulator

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


def _simulator(trucks: int = 1, handling: int = 2) -> ReplaySimulator:
    """Build a simulator with both stations in one zone and a slow truck.

    Args:
        trucks: Trucks in the zone.
        handling: Handling minutes per move.

    Returns:
        The simulator.
    """
    return ReplaySimulator({"a": "z", "b": "z"}, trucks, 5, handling, truck_speed_kmh=60)


def test_trips_fail_at_empty_or_full_stations_and_minutes_are_counted() -> None:
    """A rental from an empty station and a return to a full one fail, and are not applied."""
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

    assert (result.failed_rentals, result.failed_returns) == (1, 1)
    assert result.empty_series == (2, 1, 1)
    assert result.full_series == (0, 1, 1)
    assert (result.empty_minutes, result.full_minutes) == (4, 2)


def test_returns_are_applied_before_rentals_in_the_same_minute() -> None:
    """A bike returned in a minute can be rented in that minute."""
    replay = _replay(
        {"a": (0, 2), "b": (1, 1)},
        [StationEvent(0, "a", DEPARTURE), StationEvent(0, "a", ARRIVAL)],
        minutes=1,
    )

    assert _simulator().run(replay, NoDispatchPolicy()).failed_rentals == 0


def test_a_move_lands_after_its_travel_time_and_frees_the_truck() -> None:
    """A move of 1,113 m at 60 km/h with 2 minutes of handling lands at minute 4."""
    move = PlannedMove("b", "a", 3, 1113, "test")
    policy = ScriptedPolicy([move, PlannedMove("b", "a", 1, 1113, "no truck")])
    replay = _replay({"a": (0, 5), "b": (5, 0)}, [], minutes=6)

    result = _simulator().run(replay, policy)

    assert result.empty_series == (1, 1, 1, 1, 0, 0)
    assert result.full_series == (1, 1, 1, 1, 0, 0)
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

    result = ReplaySimulator({"a": "z", "b": "z"}, 1, 1, 3, 20).run(replay, policy)

    # One cycle later the truck is still on its way, so the policy sees it as delivered.
    statuses = policy.seen[1][0]
    assert (statuses["a"].bikes_available, statuses["b"].bikes_available) == (4, 0)
    # One bike was rented from b before the truck arrived, so only one bike was carried.
    assert result.bikes_moved == 1
