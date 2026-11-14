"""Replay of recorded snapshots into a sink."""

import logging
import time
from collections.abc import Callable
from datetime import datetime

from bixi_collector.ports.snapshot_archive import SnapshotArchive
from bixi_collector.ports.snapshot_sink import SnapshotSink

logger = logging.getLogger(__name__)


class SnapshotReplay:
    """Writes recorded snapshots to a sink in order, optionally paced like the recording.

    Attributes:
        snapshots: Snapshots replayed so far.
        failed_snapshots: Snapshots whose write raised an error.
        first_fetched_at: Fetch time of the first replayed snapshot.
        last_fetched_at: Fetch time of the last replayed snapshot.
    """

    def __init__(
        self,
        archive: SnapshotArchive,
        sink: SnapshotSink,
        speed: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Initialize the replay.

        Args:
            archive: Source of recorded snapshots.
            sink: Receives each snapshot.
            speed: Speed factor relative to the recording, where 0 means as fast as possible.
            clock: Monotonic clock in seconds.
            sleep: Waits a number of seconds.
        """
        self._archive = archive
        self._sink = sink
        self._speed = speed
        self._clock = clock
        self._sleep = sleep
        self.snapshots = 0
        self.failed_snapshots = 0
        self.first_fetched_at: datetime | None = None
        self.last_fetched_at: datetime | None = None

    def run(self, feed: str, start: datetime | None, end: datetime | None) -> None:
        """Replay every recorded snapshot of a feed in the selected range.

        Args:
            feed: Name of the feed.
            start: If set, skip snapshots fetched before this UTC time.
            end: If set, skip snapshots fetched at or after this UTC time.
        """
        origin_clock = self._clock()
        for snapshot in self._archive.snapshots(feed, start, end):
            if self.first_fetched_at is None:
                self.first_fetched_at = snapshot.fetched_at
            if self._speed > 0:
                # Pacing against the first snapshot keeps small delays from adding up.
                offset = (snapshot.fetched_at - self.first_fetched_at).total_seconds()
                delay = origin_clock + offset / self._speed - self._clock()
                if delay > 0:
                    self._sleep(delay)
            try:
                self._sink.write(snapshot)
            # One failed snapshot is counted and the replay continues.
            except Exception as error:
                self.failed_snapshots += 1
                logger.warning("Snapshot fetched at %s failed: %s", snapshot.fetched_at, error)
            self.snapshots += 1
            self.last_fetched_at = snapshot.fetched_at
            if self.snapshots % 100 == 0:
                logger.info("Replayed %d snapshots, up to %s", self.snapshots, snapshot.fetched_at)
