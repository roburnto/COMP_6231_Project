"""Polling of a single feed."""

import logging
import threading

from bixi_collector.domain.feed_descriptor import FeedDescriptor
from bixi_collector.domain.poll_timing import PollTiming
from bixi_collector.ports.change_detector import ChangeDetector
from bixi_collector.ports.feed_fetcher import FeedFetcher
from bixi_collector.ports.snapshot_history import SnapshotHistory
from bixi_collector.ports.snapshot_sink import SnapshotSink
from bixi_collector.services.backoff import backoff_seconds

logger = logging.getLogger(__name__)

# How often a poller on standby checks whether it should stop.
_STANDBY_CHECK_SECONDS = 1.0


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
        history: SnapshotHistory | None = None,
        active: threading.Event | None = None,
        resume_sink: SnapshotSink | None = None,
    ) -> None:
        """Initialize the poller.

        Args:
            feed: The feed to poll.
            fetcher: Retrieves the feed.
            sink: Stores changed snapshots.
            detector: Decides whether a snapshot has changed.
            timing: Delays between polls and retries.
            stop: Event that ends polling when set.
            history: Previously stored snapshots, read each time polling starts so an
                unchanged feed is not stored again.
            active: Set while this node holds the collector role, or None to always poll.
            resume_sink: Receives the newest stored snapshot each time polling starts, so a
                database is brought up to the last recording even if the feed has not
                changed since. Its writes must be idempotent.
        """
        self._feed = feed
        self._fetcher = fetcher
        self._sink = sink
        self._detector = detector
        self._timing = timing
        self._stop = stop
        self._history = history
        self._active = active
        self._resume_sink = resume_sink

    def run(self) -> None:
        """Poll until the stop event is set, retrying after any failure.

        While the collector role is held by another node, the poller waits on standby.
        """
        failures = 0
        polling = False
        while not self._stop.is_set():
            if self._active is not None and not self._active.is_set():
                if polling:
                    logger.info("%s: on standby", self._feed.name)
                polling = False
                self._active.wait(_STANDBY_CHECK_SECONDS)
                continue
            if not polling:
                self._resume()
                polling = True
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

    def _resume(self) -> None:
        """Mark the last stored snapshot as seen, so polling continues where it stopped."""
        if self._history is None:
            return
        # A failed read only risks storing one unchanged snapshot again.
        try:
            snapshot = self._history.latest(self._feed.name)
        except OSError as error:
            logger.warning("%s: could not read history: %s", self._feed.name, error)
            return
        if snapshot is not None:
            self._detector.mark_stored(snapshot)
            logger.info("%s: resuming after %s", self._feed.name, snapshot.fetched_at.isoformat())
            if self._resume_sink is not None:
                self._resume_sink.write(snapshot)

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
