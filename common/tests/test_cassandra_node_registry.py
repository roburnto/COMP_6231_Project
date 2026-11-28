"""Tests for CassandraNodeRegistry with a stand-in reader."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from bixi_common.adapters.cassandra_node_registry import CassandraNodeRegistry

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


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


def test_announce_adds_the_role_with_a_ttl() -> None:
    """A role is added to the node's set, not written over the other roles."""
    reader = ScriptedReader([[], None])
    registry = CassandraNodeRegistry(FakeSession(), reader, clock=lambda: NOW)  # type: ignore[arg-type]

    assert registry.announce("node-1", "collector", {"llm_url": "http://m"}, 30) is True
    assert registry.announce("node-1", "board", {}, 30) is None
    cql, values, _, level = reader.calls[0]
    assert "roles = roles + ?" in cql
    assert values == (30, {"collector"}, {"llm_url": "http://m"}, NOW, "node-1")
    assert level == "QUORUM"


def test_nodes_skip_rows_whose_roles_expired() -> None:
    """A node whose every role expired is not live."""
    rows = [
        SimpleNamespace(
            node_id="node-1",
            roles={"board", "collector"},
            capabilities=None,
            seen_at=NOW.replace(tzinfo=None),
        ),
        SimpleNamespace(node_id="node-2", roles=None, capabilities=None, seen_at=None),
    ]
    registry = CassandraNodeRegistry(FakeSession(), ScriptedReader([rows]))  # type: ignore[arg-type]

    nodes = registry.nodes()

    assert nodes is not None and [n.node_id for n in nodes] == ["node-1"]
    assert nodes[0].roles == frozenset({"board", "collector"})
    assert nodes[0].seen_at == NOW
