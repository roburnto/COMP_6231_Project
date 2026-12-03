"""Tests for BoardRefresher's fallback from QUORUM to ONE."""

import json
from datetime import UTC, datetime

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_board.domain.board_reading import BoardReading
from bixi_dispatch_board.ports.board_read_error import BoardReadError
from bixi_dispatch_board.services.board_refresher import BoardRefresher

NOW = datetime(2026, 11, 13, 20, 41, 7, tzinfo=UTC)


class FakeSource:
    """Returns one station, or fails at the levels it is told to.

    Attributes:
        failing: Consistency levels whose reads fail.
        calls: Each (consistency, forecast hour) read.
    """

    def __init__(self) -> None:
        """Initialize a source where every level works."""
        self.failing: set[str] = set()
        self.calls: list[tuple[str, datetime]] = []

    def read(self, consistency: str, forecast_hour: datetime) -> BoardReading:
        """Return a one-station reading, or fail.

        Args:
            consistency: The level asked for.
            forecast_hour: The hour asked for.

        Returns:
            The reading.

        Raises:
            BoardReadError: If the level is set to fail.
        """
        self.calls.append((consistency, forecast_hour))
        if consistency in self.failing:
            raise BoardReadError("3 of 3 reads failed", requests=3, failed_requests=3)
        status = StationStatus(4, 6, True, True, True, None)
        stations = (Station("a", "A", None, 45.5, -73.57), Station("b", "B", None))
        return BoardReading(stations, {"a": status, "b": status}, {}, requests=3)


def test_reads_at_quorum_for_the_current_hour() -> None:
    """A healthy cluster gives a fresh QUORUM board for the hour containing now."""
    source = FakeSource()
    snapshot = BoardRefresher(source, top=10, forecast_hour=None, clock=lambda: NOW).refresh()

    assert source.calls == [("QUORUM", datetime(2026, 11, 13, 20, tzinfo=UTC))]
    assert (snapshot.consistency, snapshot.stale, snapshot.error) == ("QUORUM", False, None)
    assert [row.station_id for row in snapshot.rows] == ["a", "b"]


def test_falls_back_to_one_and_recovers() -> None:
    """A failed QUORUM read gives a stale ONE board, and the next refresh tries QUORUM again."""
    source = FakeSource()
    refresher = BoardRefresher(source, top=10, forecast_hour=None, clock=lambda: NOW)

    source.failing = {"QUORUM"}
    stale = refresher.refresh()
    source.failing = set()
    fresh = refresher.refresh()

    assert (stale.consistency, stale.stale) == ("ONE", True)
    assert (stale.requests, stale.failed_requests) == (6, 3)
    assert "QUORUM" in stale.error
    assert (fresh.consistency, fresh.stale) == ("QUORUM", False)


def test_keeps_the_last_rows_when_every_level_fails() -> None:
    """With no level readable, the previous rows stay on the page marked stale."""
    source = FakeSource()
    hour = datetime(2026, 11, 13, 20, tzinfo=UTC)
    refresher = BoardRefresher(source, top=10, forecast_hour=hour, clock=lambda: NOW)
    refresher.refresh()

    source.failing = {"QUORUM", "ONE"}
    kept = refresher.refresh()

    assert (kept.consistency, kept.stale) == ("QUORUM", True)
    assert [row.station_id for row in kept.rows] == ["a", "b"]
    assert kept.failed_requests == 6
    assert refresher.snapshot() is kept


def test_an_empty_board_when_nothing_was_ever_read() -> None:
    """The first refresh failing everywhere still gives a page with the error."""
    source = FakeSource()
    source.failing = {"QUORUM", "ONE"}
    snapshot = BoardRefresher(source, top=10, forecast_hour=None, clock=lambda: NOW).refresh()

    assert (snapshot.consistency, snapshot.stale, snapshot.rows) == (None, True, ())
    data = json.loads(json.dumps(snapshot.to_dict()))
    assert data["forecast_hour"] == "2026-11-13T20:00:00+00:00"
    assert data["consistency"] is None


def test_the_map_lists_only_stations_with_a_position_and_keeps_them_on_failure() -> None:
    """Every in-service station with a position is on the map, and a failed refresh keeps it."""
    source = FakeSource()
    refresher = BoardRefresher(source, top=1, forecast_hour=None, clock=lambda: NOW)
    assert refresher.stations()["stations"] == []
    refresher.refresh()
    source.failing = {"QUORUM", "ONE"}
    refresher.refresh()

    stations = refresher.stations()
    assert stations["top"] == 1
    assert [(s["id"], s["lat"], s["lon"], s["rank"]) for s in stations["stations"]] == [
        ("a", 45.5, -73.57, 1)
    ]
    json.dumps(stations)
