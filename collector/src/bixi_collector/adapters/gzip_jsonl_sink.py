"""Storage of snapshots as partitioned gzip JSON Lines files."""

import gzip
import json
import logging
import os
from pathlib import Path

from bixi_collector.adapters.gzip_members import member_boundaries
from bixi_collector.domain.snapshot import Snapshot

logger = logging.getLogger(__name__)


class GzipJsonlSink:
    """Appends one gzip member per snapshot to an hourly file for each feed."""

    def __init__(self, root: Path) -> None:
        """Initialize the sink.

        Args:
            root: Directory that holds one subdirectory per feed.
        """
        self._root = root
        self._checked_paths: set[Path] = set()

    def write(self, snapshot: Snapshot) -> None:
        """Append a snapshot to its hourly file and flush it to disk.

        Args:
            snapshot: The snapshot to store.

        Raises:
            OSError: If the file cannot be written.
        """
        path = self._path_for(snapshot)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._repair_once(path)

        member = gzip.compress(self._serialize(snapshot))
        try:
            with path.open("ab") as handle:
                handle.write(member)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError:
            # A failed write may leave a partial member, so the next write must repair it.
            self._checked_paths.discard(path)
            raise

    def _path_for(self, snapshot: Snapshot) -> Path:
        """Build the partitioned file path for a snapshot.

        Args:
            snapshot: The snapshot being stored.

        Returns:
            The path of its hourly file.
        """
        partition = snapshot.fetched_at.strftime("date=%Y-%m-%d")
        filename = snapshot.fetched_at.strftime("hour=%H.jsonl.gz")
        return self._root / snapshot.feed / partition / filename

    def _repair_once(self, path: Path) -> None:
        """Remove any partial final member the first time a file is written.

        Args:
            path: The file about to be appended to.
        """
        # A partial member left by a crash would make every later member unreadable.
        if path in self._checked_paths:
            return
        if path.exists():
            data = path.read_bytes()
            valid_end = member_boundaries(data)[-1]
            if valid_end < len(data):
                logger.warning(
                    "Removing %d incomplete bytes from %s",
                    len(data) - valid_end,
                    path,
                )
                with path.open("r+b") as handle:
                    handle.truncate(valid_end)
                    handle.flush()
                    os.fsync(handle.fileno())
        self._checked_paths.add(path)

    @staticmethod
    def _serialize(snapshot: Snapshot) -> bytes:
        """Encode a snapshot as one line of JSON.

        Args:
            snapshot: The snapshot to encode.

        Returns:
            The UTF-8 encoded line, including its newline.
        """
        record = {
            "fetched_at": snapshot.fetched_at.isoformat(),
            "feed": snapshot.feed,
            "last_updated": snapshot.last_updated,
            "ttl": snapshot.ttl,
            "payload": snapshot.payload,
        }
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        return f"{line}\n".encode()
