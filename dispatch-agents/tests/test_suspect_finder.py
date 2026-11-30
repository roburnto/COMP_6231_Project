"""Tests for SuspectFinder."""

from datetime import UTC, datetime, timedelta

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.suspect import ALERT, NO_ACTIVITY, STUCK_REPORT
from bixi_dispatch_agents.domain.system_alert import SystemAlert
from bixi_dispatch_agents.services.suspect_finder import SuspectFinder

NOW = datetime(2026, 11, 13, 20, 0, tzinfo=UTC)


def _status(hours_ago: float | None, installed: bool = True) -> StationStatus:
    """Build a station state last reported some hours before NOW."""
    reported = None if hours_ago is None else NOW - timedelta(hours=hours_ago)
    return StationStatus(5, 5, installed, True, True, reported)


def _stations(*ids: str) -> dict[str, Station]:
    """Build stations with distinct coordinates."""
    return {i: Station(i, i.upper(), "Ville-Marie", 45.5, -73.57) for i in ids}


def _finder(max_suspects: int = 5) -> SuspectFinder:
    """Build a finder: stuck after 24 h, quiet after 3 h, busy at 4 trips."""
    return SuspectFinder(stuck_hours=24, quiet_hours=3, busy_trips=4, max_suspects=max_suspects)


def test_quiet_lists_only_stations_between_quiet_and_stuck() -> None:
    """Fresh, stuck, epoch and uninstalled stations are not quiet candidates."""
    latest = {
        "fresh": _status(0.5),
        "quiet": _status(5),
        "stuck": _status(30),
        "epoch": _status(None),
        "removed": _status(5, installed=False),
    }

    assert _finder().quiet(latest, NOW) == ["quiet"]


def test_ranks_alerts_then_stuck_then_busy_silence() -> None:
    """Each rule fires on its own station, in order of seriousness."""
    latest = {
        "alerted": _status(0.1),
        "stuck": _status(30),
        "epoch": _status(None),
        "busy": _status(5),
        "calm": _status(5),
    }
    forecasts = {"busy": DemandForecast(3, 2), "calm": DemandForecast(1, 1)}
    alert = SystemAlert("a1", "STATION_CLOSURE", frozenset({"alerted"}), "Works", None, None)

    found = _finder().find(_stations(*latest), latest, forecasts, [alert], NOW, skip=set())

    assert [(s.station.station_id, s.rule) for s in found] == [
        ("alerted", ALERT),
        ("epoch", STUCK_REPORT),
        ("stuck", STUCK_REPORT),
        ("busy", NO_ACTIVITY),
    ]
    assert "5.0 h" in found[3].detail and "5.0 trips" in found[3].detail


def test_skips_reported_uninstalled_and_expired_alerts_and_caps() -> None:
    """Already reported or uninstalled stations and past alerts are ignored, up to the cap."""
    latest = {"a": _status(30), "b": _status(40), "c": _status(50), "gone": _status(90, False)}
    expired = SystemAlert(
        "old", "STATION_CLOSURE", frozenset({"a"}), None, None, NOW - timedelta(days=1)
    )

    found = _finder(max_suspects=1).find(_stations(*latest), latest, {}, [expired], NOW, {"c"})

    assert [s.station.station_id for s in found] == ["b"]
