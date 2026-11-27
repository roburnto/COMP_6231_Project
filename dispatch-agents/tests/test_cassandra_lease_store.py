"""Tests for CassandraLeaseStore with a stand-in reader."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from bixi_dispatch_agents.adapters.cassandra_lease_store import CassandraLeaseStore

NOW = datetime(2026, 11, 26, 17, 0, tzinfo=UTC)


class FakeSession:
    """Prepares statements as their CQL."""

    def prepare(self, cql: str) -> str:
        """Return the CQL itself.

        Args:
            cql: The statement.

        Returns:
            The same CQL.
        """
        return cql


class ScriptedReader:
    """Answers each request with the next scripted result.

    Attributes:
        results: Results to return, in order.
        calls: Each (CQL, values, operation, consistency) sent.
    """

    def __init__(self, results: list[Any]) -> None:
        """Initialize the reader.

        Args:
            results: Results to return, in order.
        """
        self.results = results
        self.calls: list[tuple[str, Any, str, str]] = []

    def run(self, statement: str, values: Any, operation: str, consistency: str) -> Any:
        """Return the next result.

        Args:
            statement: The CQL.
            values: Bound values.
            operation: Name for the log.
            consistency: The level.

        Returns:
            The next scripted result.
        """
        self.calls.append((statement, values, operation, consistency))
        return self.results.pop(0)


def test_claim_and_renew_read_the_applied_column() -> None:
    """The first column of a conditional write's result says whether it applied."""
    reader = ScriptedReader([[(True,)], [(False, "other")], None])
    store = CassandraLeaseStore(FakeSession(), reader, clock=lambda: NOW)

    assert store.claim("zone:a", "me", 30) is True
    assert store.renew("zone:a", "me", 30) is False
    assert store.renew("zone:a", "me", 30) is None
    assert "IF NOT EXISTS USING TTL" in reader.calls[0][0]
    assert reader.calls[1][1] == (30, "me", NOW, "zone:a", "me")
    assert {call[3] for call in reader.calls} == {"QUORUM"}


def test_leases_convert_writetime_to_utc() -> None:
    """WRITETIME in microseconds becomes the lease's last renewal time."""
    micros = int(NOW.timestamp() * 1_000_000)
    rows = [
        SimpleNamespace(lease="zone:a", holder="me", renewed_us=micros),
        SimpleNamespace(lease="zone:b", holder=None, renewed_us=None),
    ]
    store = CassandraLeaseStore(FakeSession(), ScriptedReader([rows, None]), clock=lambda: NOW)

    leases = store.leases()

    assert leases is not None and [(r.lease, r.renewed_at) for r in leases] == [("zone:a", NOW)]
    assert store.leases() is None
