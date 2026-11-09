"""Interface for storing snapshots."""

from typing import Protocol

from bixi_collector.domain.snapshot import Snapshot


class SnapshotSink(Protocol):
    """Durably stores snapshots."""

    def write(self, snapshot: Snapshot) -> None:
        """Store one snapshot.

        Args:
            snapshot: The snapshot to store.
        """
        ...
