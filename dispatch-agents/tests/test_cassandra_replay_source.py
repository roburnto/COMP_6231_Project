"""Tests for CassandraReplaySource with a fake session and reader."""

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from bixi_dispatch_agents.adapters.cassandra_replay_source import CassandraReplaySource
from bixi_dispatch_agents.domain.station_event import ARRIVAL, DEPARTURE
from bixi_dispatch_agents.ports.replay_read_error import ReplayReadError

# 06:00 to 07:30 in Montreal on a Wednesday in August.
START = datetime(2026, 8, 12, 10, tzinfo=UTC)
END = datetime(2026, 8, 12, 11, 30, tzinfo=UTC)
TRIP = UUID("00000000-0000-0000-0000-000000000001")
STATE_AT = datetime(2026, 11, 12, 12, tzinfo=UTC)


class FakeSession:
    """Prepares a statement as its CQL text."""

    def prepare(self, cql: str) -> str:
        """Return the CQL itself.

        Args:
            cql: The statement.

        Returns:
            The statement.
        """
        return cql


class TableReader:
    """Answers each read from a function of the table and values, and records failures.

    Attributes:
        failing: Tables whose reads fail.
    """

    def __init__(self, answer: Callable[[str, tuple[Any, ...]], list[Any]]) -> None:
        """Initialize the reader.

        Args:
            answer: Rows for a table name and the read's values.
        """
        self._answer = answer
        self.failing: set[str] = set()

    def _table(self, statement: str) -> str:
        """Name the table a statement reads.

        Args:
            statement: The CQL.

        Returns:
            The table name.
        """
        return statement.split(" FROM ")[1].split()[0]

    def run(self, statement: str, values: Any, operation: str, consistency: str) -> Any:
        """Answer one read.

        Args:
            statement: The CQL.
            values: Bound values.
            operation: Ignored.
            consistency: Ignored.

        Returns:
            The rows.
        """
        return self._answer(self._table(statement), values)

    def run_each(
        self,
        statement: str,
        parameters: Sequence[tuple[Any, ...]],
        operation: str,
        consistency: str,
    ) -> list[Any]:
        """Answer one read per parameter set.

        Args:
            statement: The CQL.
            parameters: Values of each read.
            operation: Ignored.
            consistency: Ignored.

        Returns:
            Rows of each read, or None for a failing table.
        """
        table = self._table(statement)
        if table in self.failing:
            return [None for _ in parameters]
        return [self._answer(table, values) for values in parameters]


def station(station_id: str) -> SimpleNamespace:
    """Build a stations row.

    Args:
        station_id: Its ID.

    Returns:
        The row.
    """
    return SimpleNamespace(
        station_id=station_id,
        name=f"S{station_id}",
        arrondissement="Ville-Marie",
        latitude=45.5,
        longitude=-73.57,
    )


def answer(table: str, values: tuple[Any, ...]) -> list[Any]:
    """Rows for stations a and d (snapshot, d the day before), b (latest only) and c (none).

    Args:
        table: Table read.
        values: Bound values.

    Returns:
        The rows.
    """
    if table == "stations":
        return [station("a"), station("b"), station("c"), station("d")]
    station_id = values[0]
    counts = SimpleNamespace(bikes_available=3, docks_available=7)
    if table == "station_status_history":
        if station_id == "d":
            return [counts] if values[1] == date(2026, 11, 11) else []
        return [counts] if station_id == "a" else []
    if table == "station_status_latest":
        return [SimpleNamespace(bikes_available=0, docks_available=11)] if station_id == "b" else []
    if table == "station_trips_by_day":
        return [
            SimpleNamespace(
                event_time=datetime(2026, 8, 12, 10, 5, 30), direction=DEPARTURE, trip_id=TRIP
            ),
            SimpleNamespace(
                event_time=datetime(2026, 8, 12, 11, 0), direction=ARRIVAL, trip_id=None
            ),
        ]
    if table == "station_demand_forecast":
        hour = values[1]
        if station_id == "a" and hour == START:
            return [SimpleNamespace(predicted_departures=2.0, predicted_arrivals=1.0)]
        return []
    if table == "station_hourly_demand":
        assert values[1:] in ((2, 6), (2, 7))
        return [SimpleNamespace(avg_departures=4.0, avg_arrivals=0.5)] if station_id == "a" else []
    raise AssertionError(table)


def test_reads_starting_counts_trips_and_forecasts() -> None:
    """Stations start from the snapshot or half of their latest counts, or are skipped."""
    replay = CassandraReplaySource(FakeSession(), TableReader(answer)).read(START, END, STATE_AT)

    assert [s.station_id for s in replay.stations] == ["a", "b", "d"]
    assert replay.start == {"a": (3, 7), "b": (5, 6), "d": (3, 7)}
    assert replay.from_snapshot == frozenset({"a", "d"})
    assert replay.minutes == 90
    assert [(e.minute, e.station_id, e.direction) for e in replay.events] == [
        (5, "a", DEPARTURE),
        (5, "b", DEPARTURE),
        (5, "d", DEPARTURE),
        (60, "a", ARRIVAL),
        (60, "b", ARRIVAL),
        (60, "d", ARRIVAL),
    ]
    assert replay.skipped_events == 2
    # The trip ID is carried as text, and a missing one stays None.
    assert replay.events[0].trip_id == str(TRIP)
    assert replay.events[-1].trip_id is None
    next_hour = datetime(2026, 8, 12, 11, tzinfo=UTC)
    assert replay.forecasts[START]["a"].departures == 2.0
    assert replay.forecasts[next_hour]["a"].departures == 4.0
    assert "b" not in replay.forecasts[START]
    assert dict(replay.forecast_sources) == {"model": 1, "average": 1}


def test_any_failed_read_stops_the_replay() -> None:
    """A replay with missing trips would score wrongly, so a failed read raises."""
    reader = TableReader(answer)
    reader.failing.add("station_trips_by_day")

    with pytest.raises(ReplayReadError):
        CassandraReplaySource(FakeSession(), reader).read(START, END, STATE_AT)


def test_a_trip_from_a_station_without_counts_is_skipped_at_both_ends() -> None:
    """A trip from a station with no counts is skipped at both ends, so no bike appears."""
    other = UUID("00000000-0000-0000-0000-000000000002")

    def with_trip_from_c(table: str, values: tuple[Any, ...]) -> list[Any]:
        if table != "station_trips_by_day":
            return answer(table, values)
        if values[0] == "c":
            return [
                SimpleNamespace(
                    event_time=datetime(2026, 8, 12, 10, 1), direction=DEPARTURE, trip_id=other
                )
            ]
        if values[0] == "a":
            return [
                SimpleNamespace(
                    event_time=datetime(2026, 8, 12, 10, 9), direction=ARRIVAL, trip_id=other
                )
            ]
        return []

    replay = CassandraReplaySource(FakeSession(), TableReader(with_trip_from_c)).read(
        START, END, STATE_AT
    )

    assert replay.events == ()
    assert replay.skipped_events == 2
