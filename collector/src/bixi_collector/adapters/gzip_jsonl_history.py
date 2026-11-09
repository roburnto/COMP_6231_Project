"""Reading of snapshots stored as partitioned gzip JSON Lines files."""

import gzip
import json
import logging
from datetime import datetime
from pathlib import Path

from bixi_collector.adapters.gzip_members import member_boundaries
from bixi_collector.domain.snapshot import Snapshot

logger = logging.getLogger(__name__)


class GzipJsonlHistory:
    """Reads back the snapshots written by GzipJsonlSink."""

    def __init__(self, root: Path) -> None:
        """Initialize the history.

        Args:
            root: Directory that holds one subdirectory per feed.
        """
        self._root = root

    def latest(self, feed: str) -> Snapshot | None:
        """Find the most recently stored snapshot for a feed.

        Args:
            feed: Name of the feed.

        Returns:
            The newest readable snapshot, or None if the feed has none.
        """
        # Partition names sort chronologically, so the newest file comes first.
        paths = sorted((self._root / feed).glob("date=*/hour=*.jsonl.gz"), reverse=True)
        for path in paths:
            snapshot = self._last_snapshot_in(path)
            if snapshot is not None:
                return snapshot
        return None

    @staticmethod
    def _last_snapshot_in(path: Path) -> Snapshot | None:
        """Read the last complete snapshot in a file.

        Args:
            path: The hourly file to read.

        Returns:
            The snapshot, or None if the file has no readable snapshot.
        """
        try:
            data = path.read_bytes()
            boundaries = member_boundaries(data)
            if len(boundaries) < 2:
                return None
            # Each member holds one snapshot, so only the last member needs reading.
            record = json.loads(gzip.decompress(data[boundaries[-2] : boundaries[-1]]))
            return Snapshot(
                feed=record["feed"],
                fetched_at=datetime.fromisoformat(record["fetched_at"]),
                payload=record["payload"],
            )
        except (OSError, ValueError, KeyError) as error:
            logger.warning("Could not read %s: %s", path, error)
            return None
