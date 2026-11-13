"""Interface for reading every stored snapshot of a feed."""

from collections.abc import Iterator
from datetime import datetime
from typing import Protocol

from bixi_collector.domain.snapshot import Snapshot


class SnapshotArchive(Protocol):
    """Reads back all snapshots stored for a feed, oldest first."""

    def snapshots(
        self,
        feed: str,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> Iterator[Snapshot]:
        """Read the stored snapshots of a feed in the order they were fetched.

        Args:
            feed: Name of the feed.
            start: If set, skip snapshots fetched before this UTC time.
            end: If set, skip snapshots fetched at or after this UTC time.

        Yields:
            Each readable snapshot in the selected range.
        """
        ...
