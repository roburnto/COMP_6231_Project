"""Tests for GreedyPolicy."""

from datetime import UTC, datetime

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.services.greedy_policy import GreedyPolicy

NOW = datetime(2026, 8, 12, 10, tzinfo=UTC)


def station(station_id: str, latitude: float) -> Station:
    """Build a station on one meridian.

    Args:
        station_id: Its ID.
        latitude: Its latitude.

    Returns:
        The station.
    """
    return Station(station_id, f"S{station_id}", "Ville-Marie", latitude, -73.57)


def status(bikes: int, docks: int) -> StationStatus:
    """Build an in-service status.

    Args:
        bikes: Bikes available.
        docks: Docks available.

    Returns:
        The status.
    """
    return StationStatus(bikes, docks, True, True, True, None)


ZONE = {"z": (station("empty", 45.500), station("near", 45.502), station("far", 45.510))}


def make_policy(capacity: int = 20) -> GreedyPolicy:
    """Build the policy with a threshold of 3 and a 5 km reach.

    Args:
        capacity: Truck capacity.

    Returns:
        The policy.
    """
    return GreedyPolicy(ZONE, capacity, risk_threshold=3, max_move_m=5000)


def test_an_empty_station_is_filled_from_the_nearest_station_above_half() -> None:
    """Bikes come from the nearest station with spare bikes, up to its spare and the need."""
    statuses = {"empty": status(0, 10), "near": status(8, 2), "far": status(20, 0)}

    [move] = make_policy().plan(NOW, statuses, {"z": 1})

    assert (move.from_station_id, move.to_station_id, move.bikes) == ("near", "empty", 3)


def test_a_full_station_sends_bikes_to_the_nearest_station_below_half() -> None:
    """Bikes leave a full station for the nearest one with spare docks, up to a truckload."""
    statuses = {"empty": status(10, 0), "near": status(5, 5), "far": status(0, 40)}

    [move] = make_policy(capacity=4).plan(NOW, statuses, {"z": 1})

    assert (move.from_station_id, move.to_station_id, move.bikes) == ("empty", "far", 4)


def test_no_free_truck_means_no_move_and_spares_are_not_reused() -> None:
    """Moves stop at the zone's free trucks, and one helper's spare is not promised twice."""
    stations = {"z": (*ZONE["z"], station("empty2", 45.501))}
    policy = GreedyPolicy(stations, 20, risk_threshold=3, max_move_m=5000)
    statuses = {
        "empty": status(0, 10),
        "empty2": status(1, 9),
        "near": status(7, 3),
        "far": status(5, 5),
    }

    assert policy.plan(NOW, statuses, {"z": 0}) == []
    moves = policy.plan(NOW, statuses, {"z": 2})

    # near spares 2 bikes, all to the most urgent station, so the second station gets none.
    assert [(m.from_station_id, m.to_station_id, m.bikes) for m in moves] == [("near", "empty", 2)]
