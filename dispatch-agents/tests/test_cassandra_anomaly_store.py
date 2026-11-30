"""Tests for CassandraAnomalyStore with a stand-in reader."""

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from bixi_dispatch_agents.adapters.cassandra_anomaly_store import CassandraAnomalyStore
from bixi_dispatch_agents.domain.anomaly_report import AnomalyReport
from bixi_dispatch_agents.ports.anomaly_read_error import AnomalyReadError

POLLED = datetime(2026, 11, 28, 4, 0)


class FakeSession:
    """Prepares statements as their CQL."""

    def prepare(self, cql: str) -> str:
        """Return the CQL itself."""
        return cql


class ScriptedReader:
    """Answers each request with the next scripted result, and records the requests.

    Attributes:
        results: Results to return, in order.
        calls: Each (CQL, values, operation, consistency) sent.
    """

    def __init__(self, *results: Any) -> None:
        """Initialize the reader with its results."""
        self.results = list(results)
        self.calls: list[tuple[str, Any, str, str]] = []

    def run(self, statement: str, values: Any, operation: str, consistency: str) -> Any:
        """Return the next result."""
        self.calls.append((statement, values, operation, consistency))
        return self.results.pop(0)

    def run_each(
        self, statement: str, parameters: list[Any], operation: str, consistency: str
    ) -> list[Any]:
        """Return the next result for each parameter set."""
        return [self.run(statement, values, operation, consistency) for values in parameters]


def _latest(station_id: str, seen: datetime | None) -> SimpleNamespace:
    """Build a station_status_latest row last seen at a time."""
    return SimpleNamespace(
        station_id=station_id,
        bikes_available=2,
        docks_available=8,
        is_installed=True,
        is_renting=True,
        is_returning=True,
        reported_at=POLLED - timedelta(hours=3),
        last_seen_at=seen,
    )


def test_latest_keeps_only_stations_in_recent_polls() -> None:
    """A station missing from the feed for over an hour is left out as removed."""
    reader = ScriptedReader(
        [
            _latest("listed", POLLED),
            _latest("lagging", POLLED - timedelta(minutes=30)),
            _latest("removed", POLLED - timedelta(days=17)),
            _latest("never", None),
        ]
    )

    live = CassandraAnomalyStore(FakeSession(), reader).latest("QUORUM")

    assert sorted(live.statuses) == ["lagging", "listed"]
    assert live.polled_at == POLLED.replace(tzinfo=UTC)


def test_failed_read_raises() -> None:
    """A failed scan is an error, so the agent can retry at ONE."""
    with pytest.raises(AnomalyReadError):
        CassandraAnomalyStore(FakeSession(), ScriptedReader(None)).latest("QUORUM")


def test_history_reads_each_montreal_day_in_the_range() -> None:
    """A range crossing local midnight reads both day partitions, newest change first."""
    early = SimpleNamespace(**{**vars(_latest("s", None)), "reported_at": POLLED})
    late = SimpleNamespace(
        **{**vars(_latest("s", None)), "reported_at": POLLED + timedelta(hours=1)}
    )
    reader = ScriptedReader([early], [late])
    start = datetime(2026, 11, 28, 3, 0, tzinfo=UTC)

    changes = CassandraAnomalyStore(FakeSession(), reader).history(
        "s", start, start + timedelta(hours=3), "ONE"
    )

    assert [values[1] for _, values, _, _ in reader.calls] == [
        date(2026, 11, 27),
        date(2026, 11, 28),
    ]
    assert changes[0].reported_at > changes[1].reported_at


def test_write_files_the_anomaly_under_its_montreal_day() -> None:
    """The day partition is the local date of detection, at the level the state was read."""
    reader = ScriptedReader([])
    detected = datetime(2026, 11, 28, 3, 30, tzinfo=UTC)
    report = AnomalyReport(
        "s", "stuck_report", "No report for 30 h.", True, detected, "qwen2.5:3b on node-4"
    )

    assert CassandraAnomalyStore(FakeSession(), reader).write(report, "ONE")

    [(_, values, operation, level)] = reader.calls
    assert values == (
        date(2026, 11, 27),
        detected,
        "s",
        "stuck_report",
        "No report for 30 h.",
        True,
        "qwen2.5:3b on node-4",
    )
    assert (operation, level) == ("write_anomaly", "ONE")
