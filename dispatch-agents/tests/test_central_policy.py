"""Tests for CentralPolicy, one planner over every zone."""

from datetime import UTC, datetime

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.services.central_policy import CentralPolicy

NOW = datetime(2026, 8, 18, 10, 20, tzinfo=UTC)
ZONES = {
    "x": (Station("e", "Empty", "Ville-Marie", 45.500, -73.57),),
    "y": (Station("f", "Full", "Plateau", 45.502, -73.57),),
}
STATUSES = {
    "e": StationStatus(0, 10, True, True, True, None),
    "f": StationStatus(10, 0, True, True, True, None),
}


def test_one_planner_pairs_stations_across_zones_with_the_origins_truck() -> None:
    """The full station in one zone feeds the empty one in the next, if its zone has a truck."""
    policy = CentralPolicy(ZONES, {}, 20, risk_threshold=3, max_move_m=5000)

    [move] = policy.plan(NOW, STATUSES, {"x": 0, "y": 1})

    assert (move.from_station_id, move.to_station_id, move.bikes) == ("f", "e", 5)
    assert policy.plan(NOW, STATUSES, {"x": 2, "y": 0}) == []
