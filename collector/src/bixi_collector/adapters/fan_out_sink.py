"""Storage of each snapshot in several sinks."""

import logging
from collections.abc import Sequence

from bixi_collector.domain.snapshot import Snapshot
from bixi_collector.ports.snapshot_sink import SnapshotSink

logger = logging.getLogger(__name__)


class FanOutSink:
    """Writes to a primary sink, then to secondary sinks whose failures are only logged."""

    def __init__(self, primary: SnapshotSink, secondaries: Sequence[SnapshotSink]) -> None:
        """Initialize the sink.

        Args:
            primary: The sink that must succeed, such as the raw files.
            secondaries: Sinks that must never stop the primary from recording.
        """
        self._primary = primary
        self._secondaries = tuple(secondaries)

    def write(self, snapshot: Snapshot) -> None:
        """Store a snapshot in the primary sink and then in each secondary sink.

        Args:
            snapshot: The snapshot to store.

        Raises:
            Exception: Whatever the primary sink raises, so the poller retries it.
        """
        self._primary.write(snapshot)
        for sink in self._secondaries:
            # The raw files are already written, so a secondary failure loses nothing there.
            try:
                sink.write(snapshot)
            except Exception:
                logger.exception("%s: secondary sink failed", snapshot.feed)
