"""Tests for MovePlanner."""

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.services.move_planner import MovePlanner


def station(station_id: str, latitude: float) -> Station:
    """Build a station on one meridian, so distance follows latitude.

    Args:
        station_id: The station ID.
        latitude: Its latitude.

    Returns:
        The station.
    """
    return Station(station_id, f"S{station_id}", "Ville-Marie", latitude, -73.57)


def status(bikes: int, docks: int, in_service: bool = True) -> StationStatus:
    """Build a station's state.

    Args:
        bikes: Bikes available.
        docks: Docks available.
        in_service: Whether it is installed, renting and returning.

    Returns:
        The state.
    """
    return StationStatus(bikes, docks, in_service, True, True, None)


def test_fills_an_empty_station_from_the_nearest_donor() -> None:
    """The empty station gets bikes from the closer of two full ones, up to its target."""
    stations = [station("empty", 45.500), station("near", 45.501), station("far", 45.520)]
    statuses = {"empty": status(0, 20), "near": status(18, 2), "far": status(18, 2)}
    planner = MovePlanner(truck_capacity=20, trucks=1, risk_threshold=3, max_move_m=5000)

    result = planner.plan(stations, statuses, {})
    moves, at_risk = list(result.moves), result.at_risk

    assert at_risk == 3
    near = [m for m in moves if m.from_station_id == "near"]
    assert near and near[0].to_station_id == "empty"
    # One truck makes one trip: the near donor's 8 spare bikes, with 2 left short for trading.
    assert sum(m.bikes for m in moves if m.to_station_id == "empty") == 8
    assert ("empty", "bikes", 2) in [(s.station_id, s.kind, s.bikes) for s in result.shortages]
    assert "Sempty" in near[0].reason
    assert 100 < near[0].distance_m < 120


def test_forecast_demand_creates_risk() -> None:
    """A station with bikes now but heavy forecast departures is planned for."""
    stations = [station("busy", 45.500), station("spare", 45.501)]
    statuses = {"busy": status(6, 14), "spare": status(16, 4)}
    forecasts = {"busy": DemandForecast(departures=8.0, arrivals=1.0)}
    planner = MovePlanner(truck_capacity=20, trucks=1, risk_threshold=3, max_move_m=5000)

    result = planner.plan(stations, statuses, forecasts)
    moves, at_risk = list(result.moves), result.at_risk

    assert at_risk == 1
    assert [(m.from_station_id, m.to_station_id) for m in moves] == [("spare", "busy")]
    assert moves[0].bikes == 6


def test_respects_truck_budget_and_move_size() -> None:
    """No move exceeds one truck, and the total stays within the zone's trucks."""
    stations = [station(str(i), 45.5 + i * 0.001) for i in range(6)]
    statuses = {
        "0": status(0, 40),
        "1": status(0, 40),
        "2": status(0, 40),
        "3": status(40, 0),
        "4": status(40, 0),
        "5": status(40, 0),
    }
    planner = MovePlanner(truck_capacity=5, trucks=2, risk_threshold=3, max_move_m=5000)

    moves = planner.plan(stations, statuses, {}).moves

    assert all(m.bikes <= 5 for m in moves)
    assert sum(m.bikes for m in moves) == 10


def test_plans_at_most_one_move_per_truck() -> None:
    """A truck makes one trip, so the largest move is kept and the rest is left for trading."""
    stations = [station("near", 45.500), station("donor", 45.501), station("far", 45.503)]
    statuses = {"near": status(0, 6), "donor": status(12, 0), "far": status(0, 6)}
    planner = MovePlanner(truck_capacity=20, trucks=1, risk_threshold=3, max_move_m=5000)

    result = planner.plan(stations, statuses, {})

    assert [(m.from_station_id, m.to_station_id, m.bikes) for m in result.moves] == [
        ("donor", "near", 3)
    ]
    assert [(s.station_id, s.kind, s.bikes) for s in result.shortages] == [
        ("donor", "docks", 3),
        ("far", "bikes", 3),
    ]


def test_ignores_out_of_service_distant_and_safe_stations() -> None:
    """Nothing moves when the only donor is too far or the stations are not at risk."""
    stations = [station("empty", 45.500), station("far", 45.600), station("off", 45.5001)]
    statuses = {"empty": status(0, 20), "far": status(18, 2), "off": status(18, 2, False)}
    planner = MovePlanner(truck_capacity=20, trucks=2, risk_threshold=3, max_move_m=5000)

    result = planner.plan(stations, statuses, {})
    moves, at_risk = list(result.moves), result.at_risk

    assert moves == []
    assert at_risk == 2

    safe = MovePlanner(truck_capacity=20, trucks=2, risk_threshold=3, max_move_m=5000)
    calm = {"empty": status(8, 12), "far": status(12, 8)}
    calm_result = safe.plan(stations[:2], calm, {})
    assert (calm_result.moves, calm_result.at_risk, calm_result.shortages) == ((), 0, ())


def test_reports_what_the_zone_leaves_short_and_spare() -> None:
    """An empty station with no donor is short, and a station above target spares bikes."""
    stations = [station("empty", 45.500), station("far", 45.600), station("rich", 45.6001)]
    statuses = {"empty": status(0, 20), "far": status(16, 4), "rich": status(15, 5)}
    planner = MovePlanner(truck_capacity=20, trucks=2, risk_threshold=3, max_move_m=5000)

    result = planner.plan(stations, statuses, {})

    assert result.moves == ()
    assert [(s.station_id, s.kind, s.bikes) for s in result.shortages] == [("empty", "bikes", 10)]
    assert [(s.station_id, s.kind, s.bikes) for s in result.spares] == [
        ("far", "bikes", 6),
        ("rich", "bikes", 5),
    ]


def test_a_higher_threshold_for_one_cycle_acts_on_more_stations() -> None:
    """A threshold given to plan replaces the usual one for that cycle only."""
    stations = (
        Station("low", "Low", "Ville-Marie", 45.500, -73.57),
        Station("rich", "Rich", "Ville-Marie", 45.501, -73.57),
    )
    statuses = {
        "low": StationStatus(5, 15, True, True, True, None),
        "rich": StationStatus(15, 5, True, True, True, None),
    }
    planner = MovePlanner(truck_capacity=20, trucks=2, risk_threshold=3, max_move_m=5000)

    usual = planner.plan(stations, statuses, {})
    early = planner.plan(stations, statuses, {}, 6)

    assert usual.moves == ()
    assert [(m.from_station_id, m.to_station_id) for m in early.moves] == [("rich", "low")]


def test_each_reason_says_why_the_move_sits_where_it_does() -> None:
    """With two trucks, the first reason says it is largest and the second says it follows it."""
    stations = [
        station("e1", 45.500),
        station("e2", 45.510),
        station("d1", 45.501),
        station("d2", 45.511),
    ]
    statuses = {"e1": status(0, 20), "e2": status(8, 12), "d1": status(19, 1), "d2": status(19, 1)}
    forecasts = {"e2": DemandForecast(departures=6.0, arrivals=0.0)}
    planner = MovePlanner(truck_capacity=20, trucks=2, risk_threshold=3, max_move_m=5000)

    moves = planner.plan(stations, statuses, forecasts).moves

    assert len(moves) == 2
    assert "goes first because it moves the most bikes" in moves[0].reason
    assert f"takes {moves[0].bikes} bikes from" in moves[0].reason
    assert "comes after the move of" in moves[1].reason or "as many bikes" in moves[1].reason


def test_reasons_never_show_negative_projections_and_say_when_a_station_runs_out() -> None:
    """A station forecast below zero reads as 0.0, with the minutes until it runs out."""
    stations = [station("busy", 45.500), station("full", 45.501)]
    statuses = {"busy": status(3, 17), "full": status(17, 3)}
    forecasts = {"busy": DemandForecast(departures=6.0, arrivals=0.0)}
    planner = MovePlanner(truck_capacity=20, trucks=1, risk_threshold=3, max_move_m=5000)

    moves = planner.plan(stations, statuses, forecasts).moves

    assert moves
    assert "-" not in moves[0].reason.split(" The truck takes")[0]
    assert "projected to have 0.0 within the hour" in moves[0].reason
    assert "running out of bikes in about 30 min" in moves[0].reason
