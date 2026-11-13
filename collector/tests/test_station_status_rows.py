"""Tests for station_status_rows."""

from datetime import UTC, date, datetime

from bixi_collector.domain.snapshot import Snapshot
from bixi_collector.services.station_status_rows import station_status_rows

FETCHED_AT = datetime(2026, 11, 10, 13, 8, 30, tzinfo=UTC)


def _snapshot(*stations: dict) -> Snapshot:
    """Build a station_status snapshot holding the given stations."""
    return Snapshot("station_status", FETCHED_AT, {"data": {"stations": list(stations)}})


def _station(**overrides: object) -> dict:
    """Build one station entry shaped like BIXI's feed."""
    station = {
        "station_id": "1",
        "num_bikes_available": 4,
        "num_docks_available": 19,
        "is_installed": 1,
        "is_renting": 1,
        "is_returning": 0,
        "last_reported": 1794315377,
    }
    station.update(overrides)
    return station


def test_maps_feed_fields_to_columns() -> None:
    """Counts, flags and times are taken from the station entry."""
    [row] = station_status_rows(_snapshot(_station()))

    assert row.station_id == "1"
    assert row.bikes_available == 4
    assert row.docks_available == 19
    assert (row.is_installed, row.is_renting, row.is_returning) == (True, True, False)
    assert row.reported_at == datetime.fromtimestamp(1794315377, UTC)
    assert row.last_seen_at == FETCHED_AT


def test_missing_flags_are_null() -> None:
    """A feed without the out-of-service flags leaves them unknown."""
    station = _station()
    for flag in ("is_installed", "is_renting", "is_returning"):
        del station[flag]

    [row] = station_status_rows(_snapshot(station))

    assert (row.is_installed, row.is_renting, row.is_returning) == (None, None, None)


def test_boolean_flags_are_accepted() -> None:
    """The GBFS spec allows real booleans as well as BIXI's 0 and 1."""
    [row] = station_status_rows(_snapshot(_station(is_installed=True, is_renting=False)))

    assert (row.is_installed, row.is_renting) == (True, False)


def test_day_uses_montreal_time() -> None:
    """A report at 03:30 UTC belongs to the previous Montreal day."""
    reported = int(datetime(2026, 11, 10, 3, 30, tzinfo=UTC).timestamp())

    [row] = station_status_rows(_snapshot(_station(last_reported=reported)))

    assert row.day == date(2026, 11, 9)


def test_day_after_montreal_midnight() -> None:
    """A report at 05:30 UTC in winter is after midnight in Montreal."""
    reported = int(datetime(2026, 11, 10, 5, 30, tzinfo=UTC).timestamp())

    [row] = station_status_rows(_snapshot(_station(last_reported=reported)))

    assert row.day == date(2026, 11, 10)


def test_epoch_report_times_have_no_history_key() -> None:
    """A last_reported near 1970 is kept for latest state but has no report time or day."""
    [row] = station_status_rows(_snapshot(_station(last_reported=86_400)))

    assert row.reported_at is None
    assert row.day is None
    assert row.bikes_available == 4


def test_skips_entries_without_a_station_id() -> None:
    """Entries with no usable ID are dropped, and numeric IDs become text."""
    rows = station_status_rows(_snapshot(_station(station_id=None), _station(station_id=7)))

    assert [row.station_id for row in rows] == ["7"]


def test_payload_without_stations_gives_no_rows() -> None:
    """A malformed payload produces nothing rather than an error."""
    snapshot = Snapshot("station_status", FETCHED_AT, {"data": None})

    assert station_status_rows(snapshot) == []
