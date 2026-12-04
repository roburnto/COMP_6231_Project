"""Tests for TruckRouter."""

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.services.move_planner import MovePlanner
from bixi_dispatch_agents.services.truck_router import TruckRouter

STATIONS = {
    s.station_id: s
    for s in (
        Station("a", "A", "Ville-Marie", 45.500, -73.57),
        Station("b", "B", "Ville-Marie", 45.501, -73.57),
        Station("c", "C", "Ville-Marie", 45.502, -73.57),
        Station("d", "D", "Ville-Marie", 45.503, -73.57),
        Station("far", "Far", "Ville-Marie", 45.600, -73.57),
    )
}


def move(origin: str, destination: str, bikes: int) -> PlannedMove:
    """Build a move with its real distance.

    Args:
        origin: Station the bikes leave.
        destination: Station they go to.
        bikes: Bikes moved.

    Returns:
        The move.
    """
    distance = MovePlanner.distance_m(STATIONS[origin], STATIONS[destination])
    return PlannedMove(origin, destination, bikes, distance, "test")


def stops(route) -> list[str]:
    """Describe a route's stops.

    Args:
        route: The route.

    Returns:
        Each stop as "+station" for a pickup or "-station" for a drop.
    """
    return [("+" if s.pickup else "-") + s.station_id for s in route.stops]


def test_one_move_per_truck_gives_each_move_the_nearest_free_truck() -> None:
    """With chaining off, moves take trucks in order, nearest first, and the rest wait."""
    router = TruckRouter(20, 1, 60, 10, 20)
    moves = [move("a", "b", 5), move("c", "d", 5), move("b", "c", 5)]

    routes, left = router.route(moves, [(0, "far"), (1, "a")], STATIONS)

    assert [(r.truck, stops(r)) for r in routes] == [(1, ["+a", "-b"]), (0, ["+c", "-d"])]
    assert left == [moves[2]]
    assert routes[0].drive_minutes == 0


def test_free_trucks_are_used_before_stops_are_chained() -> None:
    """Two moves and two free trucks give two single trips, not one chain."""
    router = TruckRouter(20, 3, 60, 10, 20)

    routes, left = router.route(
        [move("a", "b", 5), move("c", "d", 5)], [(0, None), (1, None)], STATIONS
    )

    assert sorted(stops(r) for r in routes) == [["+a", "-b"], ["+c", "-d"]]
    assert left == []


def test_a_truck_fills_up_then_splits_its_load_over_two_stations() -> None:
    """One truck loads twice at one station, in one handling, and drops at two others."""
    router = TruckRouter(20, 3, 60, 10, 20)

    routes, left = router.route([move("a", "c", 10), move("a", "d", 10)], [(0, None)], STATIONS)

    assert left == []
    assert [stops(r) for r in routes] == [["+a", "+a", "-c", "-d"]]


def test_a_chain_never_holds_more_than_the_truck() -> None:
    """Loads that do not fit together are carried one after the other."""
    router = TruckRouter(20, 3, 60, 10, 20)

    routes, _ = router.route([move("a", "c", 15), move("b", "d", 15)], [(0, None)], STATIONS)

    assert [stops(r) for r in routes] == [["+a", "-c", "+b", "-d"]]


def test_moves_beyond_the_truck_or_time_limit_are_left_out() -> None:
    """A truck chains at most its share of moves, within the route's time limit."""
    moves = [move("a", "b", 5), move("c", "d", 5), move("b", "c", 5)]

    routes, left = TruckRouter(20, 2, 60, 10, 20).route(moves, [(0, None)], STATIONS)
    assert len(routes[0].stops) == 4
    assert left == [moves[2]]

    routes, left = TruckRouter(20, 3, 15, 10, 20).route(moves, [(0, None)], STATIONS)
    assert len(routes[0].stops) == 2
    assert left == moves[1:]


def test_label_marks_each_move_with_its_truck_and_stops() -> None:
    """Routed moves carry their truck and the positions of their pickup and drop."""
    router = TruckRouter(20, 3, 60, 10, 20)
    routes, _ = router.route([move("a", "c", 10), move("a", "d", 10)], [(1, None)], STATIONS)

    labelled = TruckRouter.label(routes)

    assert [(m.from_station_id, m.truck, m.pickup_stop, m.drop_stop) for m in labelled] == [
        ("a", 1, 1, 2),
        ("a", 1, 0, 3),
    ]
