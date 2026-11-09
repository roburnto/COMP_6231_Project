"""Interface for reading stored snapshots."""

from typing import Protocol

from bixi_collector.domain.snapshot import Snapshot


class SnapshotHistory(Protocol):
    """Reads back snapshots that were stored earlier."""

    def latest(self, feed: str) -> Snapshot | None:
        """Find the most recently stored snapshot for a feed.

        Args:
            feed: Name of the feed.

        Returns:
            The newest stored snapshot, or None if the feed has none.
        """
        ...
