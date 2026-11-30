"""The Cluster View's content after one refresh."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from bixi_common.domain.node_record import NodeRecord

from bixi_dispatch_board.domain.ring_host import RingHost


@dataclass(frozen=True)
class ClusterSnapshot:
    """The ring, the nodes' roles and this board's recent requests.

    Attributes:
        generated_at: UTC time of the refresh.
        hosts: Cassandra nodes in the ring.
        nodes: Entries in node_registry, or None if the read failed. Includes the
            pipeline's progress entry while a load runs.
        requests: This board's requests in the recent window, by consistency level, with
            "successes", "failures" and "errors" by error type.
        window_seconds: Length of that window.
    """

    generated_at: datetime
    hosts: tuple[RingHost, ...]
    nodes: tuple[NodeRecord, ...] | None
    requests: Mapping[str, Mapping[str, Any]]
    window_seconds: int

    def to_dict(self) -> dict[str, Any]:
        """Convert the snapshot to JSON-compatible values.

        Returns:
            The snapshot, with times in ISO 8601 format.
        """
        nodes = None
        if self.nodes is not None:
            nodes = [
                {
                    "node_id": node.node_id,
                    "roles": sorted(node.roles),
                    "capabilities": dict(node.capabilities),
                    "seen_at": None if node.seen_at is None else node.seen_at.isoformat(),
                }
                for node in sorted(self.nodes, key=lambda node: node.node_id)
            ]
        return {
            "generated_at": self.generated_at.isoformat(),
            "hosts": [host.to_dict() for host in self.hosts],
            "nodes": nodes,
            "requests": {level: dict(counts) for level, counts in self.requests.items()},
            "window_seconds": self.window_seconds,
        }
