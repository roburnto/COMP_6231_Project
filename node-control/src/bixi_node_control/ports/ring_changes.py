"""Interface for finding a node that is joining or leaving the ring."""

from typing import Protocol


class RingChanges(Protocol):
    """Tells whether the ring is changing, as seen from one Cassandra container."""

    def changing(self, container: str) -> bool:
        """Check for a node joining, leaving or moving.

        Args:
            container: A running Cassandra container on this machine to ask.

        Returns:
            Whether any node is joining, leaving or moving.
        """
        ...
