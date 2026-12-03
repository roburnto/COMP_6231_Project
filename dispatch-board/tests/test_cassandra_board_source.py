"""Tests for CassandraBoardSource with a stand-in session."""

from collections.abc import Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from bixi_common.adapters.logged_reader import LoggedReader
from bixi_common.domain.request_record import RequestRecord

from bixi_dispatch_board.adapters.cassandra_board_source import CassandraBoardSource
from bixi_dispatch_board.ports.board_read_error import BoardReadError

HOUR = datetime(2026, 11, 13, 20, tzinfo=UTC)


class FakeSession:
    """Answers the board's three statements from fixed rows.

    Attributes:
        profiles: Execution profile of each request.
    """

    def __init__(self, fail: Callable[[str, tuple[Any, ...]], bool] = lambda *_: False) -> None:
        """Initialize the session.

        Args:
            fail: Decides whether a per-station read fails, from its CQL and values.
        """
        self._fail = fail
        self.profiles: list[str] = []
        self.scan_fails = False

    def prepare(self, cql: str) -> SimpleNamespace:
        """Prepare a statement.

        Args:
            cql: The statement's CQL.

        Returns:
            A stand-in holding the CQL.
        """
        return SimpleNamespace(cql=cql)

    def execute(self, statement: SimpleNamespace, execution_profile: str) -> list[Any]:
        """Return two stations.

        Args:
            statement: The stations scan.
            execution_profile: The level used.

        Returns:
            The station rows.

        Raises:
            TimeoutError: If the scan is set to fail.
        """
        self.profiles.append(execution_profile)
        if self.scan_fails:
            raise TimeoutError("fake")
        return [
            SimpleNamespace(
                station_id="1",
                name="Berri",
                arrondissement="Ville-Marie",
                latitude=45.515,
                longitude=-73.561,
            ),
            SimpleNamespace(
                station_id="2", name=None, arrondissement=None, latitude=None, longitude=None
            ),
        ]

    def execute_async(
        self, statement: SimpleNamespace, values: tuple[Any, ...], execution_profile: str
    ) -> SimpleNamespace:
        """Answer a per-station read at once.

        Args:
            statement: The prepared statement.
            values: Bound values, starting with the station ID.
            execution_profile: The level used.

        Returns:
            A finished future.
        """
        self.profiles.append(execution_profile)
        failed = self._fail(statement.cql, values)
        rows: list[Any] = []
        if values[0] == "1" and "station_status_latest" in statement.cql:
            rows = [
                SimpleNamespace(
                    bikes_available=3,
                    docks_available=None,
                    is_installed=True,
                    is_renting=None,
                    is_returning=True,
                    reported_at=datetime(2026, 11, 13, 20, 30),
                )
            ]
        elif values[0] == "1":
            rows = [SimpleNamespace(predicted_departures=2.5, predicted_arrivals=None)]

        def add_callbacks(callback: Callable[[Any], None], errback: Callable[[Any], None]) -> None:
            """Call back straight away.

            Args:
                callback: Called with the rows on success.
                errback: Called with the error on failure.
            """
            if failed:
                errback(TimeoutError("fake"))
            else:
                callback(rows)

        return SimpleNamespace(add_callbacks=add_callbacks)


class ListLog:
    """Keeps request entries in a list.

    Attributes:
        entries: The recorded entries.
    """

    def __init__(self) -> None:
        """Initialize an empty log."""
        self.entries: list[RequestRecord] = []

    def record(self, entry: RequestRecord) -> None:
        """Keep one entry.

        Args:
            entry: The finished request.
        """
        self.entries.append(entry)


def test_reads_each_station_by_key_and_logs_every_read() -> None:
    """One scan plus two reads per station, all at the asked level and all logged."""
    session = FakeSession()
    log = ListLog()

    reading = CassandraBoardSource(session, LoggedReader(session, log, concurrency=2)).read(
        "QUORUM", HOUR
    )

    assert reading.requests == 5
    assert set(session.profiles) == {"QUORUM"}
    assert [e.operation for e in log.entries].count("read_latest") == 2
    assert all(e.success and e.consistency == "QUORUM" for e in log.entries)
    status = reading.statuses["1"]
    assert (status.bikes_available, status.docks_available, status.in_service) == (3, 0, True)
    assert status.reported_at == datetime(2026, 11, 13, 20, 30, tzinfo=UTC)
    assert reading.forecasts["1"].arrivals == 0.0
    assert set(reading.statuses) == set(reading.forecasts) == {"1"}
    assert reading.stations[1].name == "2"


def test_any_failed_read_fails_the_level() -> None:
    """A single failed per-station read raises, with the failure counted and logged."""
    session = FakeSession(fail=lambda cql, values: "forecast" in cql and values[0] == "2")
    log = ListLog()

    with pytest.raises(BoardReadError) as caught:
        CassandraBoardSource(session, LoggedReader(session, log, concurrency=2)).read(
            "QUORUM", HOUR
        )

    assert (caught.value.requests, caught.value.failed_requests) == (5, 1)
    assert [e.error for e in log.entries if not e.success] == ["TimeoutError"]


def test_a_failed_scan_still_reads_each_known_station() -> None:
    """After a failed scan the last station list is used, so per-station failures still show."""
    session = FakeSession()
    log = ListLog()
    source = CassandraBoardSource(session, LoggedReader(session, log, concurrency=2))

    session.scan_fails = True
    with pytest.raises(BoardReadError) as first:
        source.read("QUORUM", HOUR)
    session.scan_fails = False
    source.read("QUORUM", HOUR)
    session.scan_fails = True
    with pytest.raises(BoardReadError) as later:
        source.read("QUORUM", HOUR)

    assert (first.value.requests, first.value.failed_requests) == (1, 1)
    assert (later.value.requests, later.value.failed_requests) == (5, 1)
    assert [e.operation for e in log.entries[-5:]].count("read_forecast") == 2
