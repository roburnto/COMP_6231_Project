"""Interface for detecting changed snapshots."""

from typing import Protocol

from bixi_collector.domain.snapshot import Snapshot


class ChangeDetector(Protocol):
    """Decides whether a snapshot differs from the last one stored."""

    def has_changed(self, snapshot: Snapshot) -> bool:
        """Check a snapshot against the last one stored for its feed.

        Args:
            snapshot: The snapshot to check.

        Returns:
            True if the snapshot differs or the feed has no stored snapshot.
        """
        ...

    def mark_stored(self, snapshot: Snapshot) -> None:
        """Record a snapshot as the last one stored for its feed.

        Args:
            snapshot: The snapshot that was stored.
        """
        ...
