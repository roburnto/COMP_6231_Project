"""Tests for PriorityPolicy, the emulation of BIXI's own priority rules."""

from datetime import UTC, datetime

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.services.priority_policy import PriorityPolicy

NOW = datetime(2026, 8, 18, 10, tzinfo=UTC)


def station(station_id: str, latitude: float) -> Station:
    """Build a station on one meridian, where 0.001 degrees is about 111 m.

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


ZONE = {
    "z": (
        station("metro_st", 45.5200),
        station("donor_m", 45.5220),
        station("beside", 45.5245),
        station("low", 45.5260),
        station("lonely", 45.5400),
        station("donor_l", 45.5420),
    )
}
STATUSES = {
    "metro_st": status(1, 19),
    "donor_m": status(15, 5),
    "beside": status(19, 1),
    "low": status(4, 16),
    "lonely": status(1, 19),
    "donor_l": status(15, 5),
}
METRO = (station("metro", 45.5150),)


def make_policy(zones: dict, metro: tuple = METRO) -> PriorityPolicy:
    """Build the policy with a threshold of 3 and a 5 km reach.

    Args:
        zones: Stations of each zone.
        metro: Metro stations.

    Returns:
        The policy.
    """
    return PriorityPolicy(zones, metro, 20, risk_threshold=3, max_move_m=5000)


def test_metro_stations_come_next_then_their_neighbours_and_the_rest_wait() -> None:
    """A station by a metro is served, then an unbalanced one next to it, but not a far one."""
    moves = make_policy(ZONE).plan(NOW, STATUSES, {"z": 5})

    assert [(m.from_station_id, m.to_station_id, m.bikes) for m in moves] == [
        ("donor_m", "metro_st", 5),
        ("beside", "low", 6),
    ]
    assert "near a metro" in moves[0].reason
    assert "next to a chosen station" in moves[1].reason


def test_without_metro_data_only_critical_stations_and_their_neighbours_are_served() -> None:
    """With no metro stations the second part is empty, so these stations all wait."""
    assert make_policy(ZONE, metro=()).plan(NOW, STATUSES, {"z": 5}) == []


def test_critical_stations_come_first_and_trucks_limit_the_count() -> None:
    """An empty station with no stocked station within 600 m beats one near a metro."""
    zones = {
        "z": (
            station("metro_st", 45.5200),
            station("donor_m", 45.5220),
            station("alone", 45.6000),
            station("helper", 45.6090),
        )
    }
    statuses = {
        "metro_st": status(1, 19),
        "donor_m": status(15, 5),
        "alone": status(0, 20),
        "helper": status(15, 5),
    }

    [move] = make_policy(zones).plan(NOW, statuses, {"z": 1})

    assert (move.from_station_id, move.to_station_id) == ("helper", "alone")
    assert "critical" in move.reason


def test_an_empty_station_next_to_one_with_bikes_is_not_critical() -> None:
    """Riders can walk 600 m to bikes, so the station waits without a metro nearby."""
    zones = {"z": (station("empty", 45.6000), station("stocked", 45.6040))}
    statuses = {"empty": status(0, 20), "stocked": status(15, 5)}

    assert make_policy(zones, metro=()).plan(NOW, statuses, {"z": 2}) == []
