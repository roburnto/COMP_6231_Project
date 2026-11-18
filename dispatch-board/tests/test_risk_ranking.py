"""Tests for rank_stations."""

from bixi_dispatch_board.domain.board_reading import BoardReading
from bixi_dispatch_board.domain.demand_forecast import DemandForecast
from bixi_dispatch_board.domain.station import Station
from bixi_dispatch_board.domain.station_status import StationStatus
from bixi_dispatch_board.services.risk_ranking import rank_stations


def _status(bikes: int, docks: int, installed: bool = True, renting: bool = True) -> StationStatus:
    """Build a latest state.

    Args:
        bikes: Bikes available.
        docks: Docks available.
        installed: Whether the station is installed.
        renting: Whether the station rents bikes.

    Returns:
        The state.
    """
    return StationStatus(bikes, docks, installed, renting, True, None)


def _reading(statuses: dict, forecasts: dict) -> BoardReading:
    """Build a reading with one station per status or forecast key.

    Args:
        statuses: Latest state by station ID.
        forecasts: Forecast by station ID.

    Returns:
        The reading.
    """
    ids = sorted(set(statuses) | set(forecasts))
    stations = tuple(Station(i, f"Station {i}", "Plateau") for i in ids)
    return BoardReading(stations, statuses, forecasts, requests=1 + 2 * len(ids))


def test_ranks_by_the_smaller_projection_with_its_kind() -> None:
    """A station losing bikes is "empty", one gaining bikes is "full", and the closest is first."""
    reading = _reading(
        {"a": _status(5, 10), "b": _status(10, 4), "c": _status(8, 8)},
        {
            "a": DemandForecast(departures=4, arrivals=1),
            "b": DemandForecast(departures=1, arrivals=3),
            "c": DemandForecast(departures=1, arrivals=1),
        },
    )

    ranked, out_of_service, without_status = rank_stations(reading)

    assert [(r.station_id, r.kind, r.score) for r in ranked] == [
        ("a", "empty", 2),
        ("b", "full", 2),
        ("c", "empty", 8),
    ]
    assert (out_of_service, without_status) == (0, 0)


def test_excludes_out_of_service_stations_and_those_without_state() -> None:
    """Stations not installed or not renting, and stations never reported, are not ranked."""
    reading = _reading(
        {
            "a": _status(0, 10, installed=False),
            "b": _status(0, 10, renting=False),
            "c": _status(3, 3),
        },
        {"d": DemandForecast(departures=9, arrivals=0)},
    )

    ranked, out_of_service, without_status = rank_stations(reading)

    assert [r.station_id for r in ranked] == ["c"]
    assert (out_of_service, without_status) == (2, 1)


def test_a_missing_forecast_means_no_net_demand() -> None:
    """Without a forecast the station is ranked on its current counts and flagged."""
    ranked, _, _ = rank_stations(_reading({"a": _status(2, 9)}, {}))

    assert ranked[0].forecast_missing
    assert (ranked[0].projected_bikes, ranked[0].projected_docks) == (2, 9)
    assert ranked[0].to_dict()["predicted_departures"] == 0
