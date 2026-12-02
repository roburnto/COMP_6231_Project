"""Interface for reading the Ray cluster's nodes."""

from typing import Protocol

from bixi_dispatch_board.domain.ray_node import RayNode


class RaySource(Protocol):
    """Reads the nodes that joined the Ray cluster."""

    def nodes(self) -> list[RayNode]:
        """Read the nodes.

        Returns:
            Every node Ray knows, alive or dead.

        Raises:
            OSError: If the dashboard cannot be reached.
            ValueError: If its answer cannot be read.
        """
        ...
