"""The Ray cluster's nodes after one refresh."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from bixi_dispatch_board.domain.ray_node import RayNode


@dataclass(frozen=True)
class RaySnapshot:
    """Ray's nodes, or why they could not be read.

    Attributes:
        generated_at: UTC time of the refresh.
        dashboard_url: The Ray dashboard the nodes were read from, or None if not set.
        nodes: The nodes, or None if they could not be read.
        error: Why the nodes could not be read, if they could not.
    """

    generated_at: datetime
    dashboard_url: str | None
    nodes: tuple[RayNode, ...] | None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert the snapshot to JSON-compatible values.

        Returns:
            The snapshot, with the alive CPU nodes counted as workers.
        """
        workers = None
        if self.nodes is not None:
            workers = sum(1 for node in self.nodes if node.alive and node.cpus > 0)
        return {
            "generated_at": self.generated_at.isoformat(),
            "dashboard_url": self.dashboard_url,
            "workers_alive": workers,
            "nodes": None if self.nodes is None else [node.to_dict() for node in self.nodes],
            "error": self.error,
        }
