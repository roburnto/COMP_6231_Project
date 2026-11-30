"""Tests for ClusterRefresher."""

from collections.abc import Mapping
from datetime import UTC, date, datetime

from bixi_common.domain.node_record import NodeRecord

from bixi_dispatch_board.domain.replica_set import ReplicaSet
from bixi_dispatch_board.domain.ring_host import RingHost
from bixi_dispatch_board.services.cluster_refresher import ClusterRefresher

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


class FakeSource:
    """A ring of one host that is up."""

    def hosts(self) -> list[RingHost]:
        """Return the ring.

        Returns:
            One host.
        """
        return [RingHost("10.0.0.1", "dc1", "rack1", True, 16, 0.75)]

    def replicas(self, station_id: str, day: date) -> ReplicaSet:
        """Not used.

        Args:
            station_id: The station.
            day: The day.

        Returns:
            An empty replica set.
        """
        return ReplicaSet(station_id, day, 0, ())


class FakeRegistry:
    """Returns fixed nodes, or None when failing.

    Attributes:
        failing: Whether reads fail.
    """

    def __init__(self) -> None:
        """Start working."""
        self.failing = False

    def announce(
        self, node_id: str, role: str, capabilities: Mapping[str, str], ttl_seconds: int
    ) -> bool | None:
        """Not used.

        Args:
            node_id: Node.
            role: Role.
            capabilities: Capabilities.
            ttl_seconds: TTL.

        Returns:
            True.
        """
        return True

    def nodes(self) -> list[NodeRecord] | None:
        """Return the nodes.

        Returns:
            A collector node and the pipeline's progress entry, or None if failing.
        """
        if self.failing:
            return None
        return [
            NodeRecord("pipeline", frozenset({"trip-data-pipeline"}), {"chunks_done": "3"}, NOW),
            NodeRecord("node-1", frozenset({"collector", "dispatch-board"}), {}, NOW),
        ]


def test_combines_ring_registry_and_request_counts() -> None:
    """One snapshot holds everything the page shows, in JSON-ready form."""
    counts = {"QUORUM": {"successes": 9, "failures": 1, "errors": {"Unavailable": 1}}}
    refresher = ClusterRefresher(FakeSource(), FakeRegistry(), lambda: counts, 60, lambda: NOW)
    assert refresher.snapshot() is None

    view = refresher.refresh().to_dict()

    assert refresher.snapshot() is not None
    assert view["hosts"][0]["ownership"] == 0.75
    assert [node["node_id"] for node in view["nodes"]] == ["node-1", "pipeline"]
    assert view["nodes"][0]["roles"] == ["collector", "dispatch-board"]
    assert view["requests"] == counts
    assert view["window_seconds"] == 60


def test_a_failed_registry_read_still_shows_the_ring() -> None:
    """Without a registry quorum the ring is still shown, since it comes from the driver."""
    registry = FakeRegistry()
    registry.failing = True
    refresher = ClusterRefresher(FakeSource(), registry, dict, 60, lambda: NOW)

    view = refresher.refresh().to_dict()

    assert view["nodes"] is None
    assert len(view["hosts"]) == 1
