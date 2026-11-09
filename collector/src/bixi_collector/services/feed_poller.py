"""Polling of a single feed."""

import logging
import threading

from bixi_collector.domain.feed_descriptor import FeedDescriptor
from bixi_collector.domain.poll_timing import PollTiming
from bixi_collector.ports.change_detector import ChangeDetector
from bixi_collector.ports.feed_fetcher import FeedFetcher
from bixi_collector.ports.snapshot_sink import SnapshotSink
from bixi_collector.services.backoff import backoff_seconds

logger = logging.getLogger(__name__)


class FeedPoller:
    """Polls one feed and stores each snapshot that has changed."""

    def __init__(
        self,
        feed: FeedDescriptor,
        fetcher: FeedFetcher,
        sink: SnapshotSink,
        detector: ChangeDetector,
        timing: PollTiming,
        stop: threading.Event,
    ) -> None:
        """Initialize the poller.

        Args:
            feed: The feed to poll.
            fetcher: Retrieves the feed.
            sink: Stores changed snapshots.
            detector: Decides whether a snapshot has changed.
            timing: Delays between polls and retries.
            stop: Event that ends polling when set.
        """
        self._feed = feed
        self._fetcher = fetcher
        self._sink = sink
        self._detector = detector
        self._timing = timing
        self._stop = stop

    def run(self) -> None:
        """Poll until the stop event is set, retrying after any failure."""
        failures = 0
        while not self._stop.is_set():
            try:
                delay = self._poll_once()
                failures = 0
            # One bad poll must not end recording for this feed.
            except Exception:
                failures += 1
                delay = backoff_seconds(
                    failures,
                    self._timing.backoff_base_seconds,
                    self._timing.backoff_max_seconds,
                )
                logger.exception(
                    "%s: poll failed (attempt %d), retrying in %ds",
                    self._feed.name,
                    failures,
                    delay,
                )
            self._stop.wait(delay)

    def _poll_once(self) -> int:
        """Fetch the feed once and store the snapshot if it changed.

        Returns:
            The delay in seconds before the next poll.
        """
        snapshot = self._fetcher.fetch(self._feed)
        if self._detector.has_changed(snapshot):
            self._sink.write(snapshot)
            self._detector.mark_stored(snapshot)
            logger.info("%s: stored snapshot", self._feed.name)
        return max(snapshot.ttl or 0, self._timing.min_poll_seconds)
