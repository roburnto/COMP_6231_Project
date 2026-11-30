"""Tests for CassandraProgressReporter."""

from datetime import UTC, datetime
from typing import Any

from bixi_pipeline.adapters.cassandra_progress_reporter import CassandraProgressReporter

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


class FakeSession:
    """Keeps each executed statement, or fails every write.

    Attributes:
        executed: Each (statement, values) executed.
        failing: Whether execute raises.
    """

    def __init__(self, failing: bool = False) -> None:
        """Initialize the session.

        Args:
            failing: Whether execute raises.
        """
        self.executed: list[tuple[str, Any]] = []
        self.failing = failing

    def prepare(self, query: str) -> str:
        """Return the query itself as the prepared statement.

        Args:
            query: The CQL.

        Returns:
            The query.
        """
        return query

    def execute(self, statement: str, values: Any) -> None:
        """Record or fail one write.

        Args:
            statement: The prepared statement.
            values: Bound values.

        Raises:
            RuntimeError: If the session is failing.
        """
        if self.failing:
            raise RuntimeError("no hosts")
        self.executed.append((statement, values))


def test_announces_chunk_counts_under_the_pipeline_entry() -> None:
    """Progress goes to node_registry as the pipeline's capabilities, with a TTL."""
    session = FakeSession()

    CassandraProgressReporter(session, clock=lambda: NOW).report(3, 8)

    [(statement, values)] = session.executed
    assert "node_registry" in statement
    assert values == (
        300,
        {"trip-data-pipeline"},
        {"chunks_done": "3", "chunks_total": "8"},
        NOW,
        "pipeline",
    )


def test_failed_write_never_raises() -> None:
    """A failed progress write leaves the load running."""
    CassandraProgressReporter(FakeSession(failing=True)).report(1, 2)
