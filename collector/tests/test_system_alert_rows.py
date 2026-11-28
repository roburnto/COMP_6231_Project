"""Tests for system_alert_rows."""

from datetime import UTC, datetime

from bixi_collector.domain.snapshot import Snapshot
from bixi_collector.services.system_alert_rows import system_alert_rows

FETCHED_AT = datetime(2026, 11, 10, 13, 0, tzinfo=UTC)


def _snapshot(*alerts: object) -> Snapshot:
    """Build a system_alerts snapshot holding the given entries."""
    return Snapshot("system_alerts", FETCHED_AT, {"data": {"alerts": list(alerts)}})


def test_converts_an_alert_with_stations_and_windows() -> None:
    """Station IDs become strings, and the windows give the earliest start and latest end."""
    [row] = system_alert_rows(
        _snapshot(
            {
                "alert_id": 7,
                "type": "STATION_CLOSURE",
                "station_ids": ["12", 34],
                "times": [{"start": 200, "end": 300}, {"start": 100, "end": 400}],
                "summary": "Closed",
                "description": "Works",
                "last_updated": 50,
            }
        )
    )

    assert row.alert_id == "7"
    assert row.type == "STATION_CLOSURE"
    assert row.station_ids == frozenset({"12", "34"})
    assert row.starts_at == datetime.fromtimestamp(100, UTC)
    assert row.ends_at == datetime.fromtimestamp(400, UTC)
    assert row.summary == "Closed"
    assert row.last_updated == datetime.fromtimestamp(50, UTC)


def test_system_wide_alert_has_no_stations_or_times() -> None:
    """Missing optional fields stay empty rather than failing."""
    [row] = system_alert_rows(_snapshot({"alert_id": "2", "type": "SYSTEM_CLOSURE"}))

    assert row.station_ids == frozenset()
    assert row.starts_at is None and row.ends_at is None and row.summary is None


def test_skips_entries_without_an_id_and_bad_payloads() -> None:
    """An entry without an alert ID is dropped, and a malformed payload gives no rows."""
    assert system_alert_rows(_snapshot({"type": "OTHER"}, "junk")) == []
    assert system_alert_rows(Snapshot("system_alerts", FETCHED_AT, {"data": None})) == []
