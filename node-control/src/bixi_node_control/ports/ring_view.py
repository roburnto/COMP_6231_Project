"""Interface for counting the Cassandra nodes up."""

from typing import Protocol


class RingView(Protocol):
    """Counts the ring's nodes as the driver sees them."""

    def counts(self) -> tuple[int, int]:
        """Count the nodes.

        Returns:
            The nodes up and the nodes in the ring.
        """
        ...
