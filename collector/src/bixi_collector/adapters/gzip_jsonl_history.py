"""Reading of snapshots stored as partitioned gzip JSON Lines files."""

import gzip
import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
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
        # Partition names sort chronologically, so the newest hour comes first. An hour may be
        # split between nodes, so the newest snapshot across its files wins.
        for paths in reversed(self._hours(feed)):
            found = [s for s in map(self._last_snapshot_in, paths) if s is not None]
            if found:
                return max(found, key=lambda snapshot: snapshot.fetched_at)
        return None

    def snapshots(
        self,
        feed: str,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> Iterator[Snapshot]:
        """Read every stored snapshot of a feed in the order it was fetched.

        Args:
            feed: Name of the feed.
            start: If set, skip snapshots fetched before this UTC time.
            end: If set, skip snapshots fetched at or after this UTC time.

        Yields:
            Each readable snapshot in the selected range.
        """
        for paths in self._hours(feed):
            hour_start = self._hour_start(paths[0])
            # Whole hours outside the range are skipped without being read.
            if hour_start is not None:
                if end is not None and hour_start >= end:
                    continue
                if start is not None and hour_start + timedelta(hours=1) <= start:
                    continue
            if len(paths) == 1:
                hour: Iterator[Snapshot] = self._snapshots_in(paths[0])
            else:
                # An hour recorded partly on two nodes is merged back into fetch order.
                merged = [s for path in paths for s in self._snapshots_in(path)]
                hour = iter(sorted(merged, key=lambda snapshot: snapshot.fetched_at))
            for snapshot in hour:
                if start is not None and snapshot.fetched_at < start:
                    continue
                if end is not None and snapshot.fetched_at >= end:
                    continue
                yield snapshot

    def _hours(self, feed: str) -> list[list[Path]]:
        """List a feed's hourly files grouped by hour, oldest hour first.

        Args:
            feed: Name of the feed.

        Returns:
            For each hour, its files: one, or one per node that recorded part of it.
        """
        hours: dict[tuple[str, str], list[Path]] = {}
        for path in sorted((self._root / feed).glob("date=*/hour=*.jsonl.gz")):
            hours.setdefault((path.parent.name, path.name[:7]), []).append(path)
        return [hours[key] for key in sorted(hours)]

    @staticmethod
    def _hour_start(path: Path) -> datetime | None:
        """Read the UTC hour a file covers from its partition names.

        Args:
            path: The hourly file.

        Returns:
            The start of the hour, or None if the names cannot be parsed.
        """
        try:
            day = path.parent.name.removeprefix("date=")
            # The name is hour=HH.jsonl.gz, or hour=HH.node=<id>.jsonl.gz on a cluster node.
            hour = path.name.removeprefix("hour=")[:2]
            return datetime.strptime(f"{day} {hour}", "%Y-%m-%d %H").replace(tzinfo=UTC)
        except ValueError:
            return None

    @staticmethod
    def _decode(member: bytes) -> Snapshot:
        """Decode one gzip member into a snapshot.

        Args:
            member: The compressed bytes of one member.

        Returns:
            The snapshot it holds.

        Raises:
            ValueError: If the member is not a valid snapshot record.
            KeyError: If a required field is missing.
        """
        record = json.loads(gzip.decompress(member))
        return Snapshot(
            feed=record["feed"],
            fetched_at=datetime.fromisoformat(record["fetched_at"]),
            payload=record["payload"],
        )

    @classmethod
    def _snapshots_in(cls, path: Path) -> Iterator[Snapshot]:
        """Read every complete snapshot in a file.

        Args:
            path: The hourly file to read.

        Yields:
            Each readable snapshot, in the order it was written.
        """
        try:
            data = path.read_bytes()
        except OSError as error:
            logger.warning("Could not read %s: %s", path, error)
            return
        boundaries = member_boundaries(data)
        for start, end in zip(boundaries, boundaries[1:], strict=False):
            try:
                yield cls._decode(data[start:end])
            except (OSError, ValueError, KeyError) as error:
                logger.warning("Skipping unreadable snapshot in %s: %s", path, error)

    @classmethod
    def _last_snapshot_in(cls, path: Path) -> Snapshot | None:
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
            return cls._decode(data[boundaries[-2] : boundaries[-1]])
        except (OSError, ValueError, KeyError) as error:
            logger.warning("Could not read %s: %s", path, error)
            return None
