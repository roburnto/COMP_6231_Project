"""Composition root that builds the collector and runs it until stopped."""

import logging
import os
import signal
import threading

from bixi_collector.adapters.data_hash_change_detector import DataHashChangeDetector
from bixi_collector.adapters.gzip_jsonl_history import GzipJsonlHistory
from bixi_collector.adapters.gzip_jsonl_sink import GzipJsonlSink
from bixi_collector.adapters.http_feed_fetcher import HttpFeedFetcher
from bixi_collector.domain.feed_descriptor import FeedDescriptor
from bixi_collector.domain.poll_timing import PollTiming
from bixi_collector.ports.change_detector import ChangeDetector
from bixi_collector.ports.feed_fetch_error import FeedFetchError
from bixi_collector.ports.feed_fetcher import FeedFetcher
from bixi_collector.ports.snapshot_history import SnapshotHistory
from bixi_collector.services.backoff import backoff_seconds
from bixi_collector.services.feed_discovery import discover_feeds
from bixi_collector.services.feed_poller import FeedPoller
from bixi_collector.settings import Settings

logger = logging.getLogger("bixi_collector")


def _discover_until_available(
    fetcher: FeedFetcher,
    settings: Settings,
    stop: threading.Event,
) -> list[FeedDescriptor]:
    """Retry feed discovery until it succeeds or the collector stops.

    Args:
        fetcher: Fetcher used to retrieve the manifest.
        settings: Manifest location and retry delays.
        stop: Event that ends the retries when set.

    Returns:
        The discovered feeds, or an empty list if stopped first.
    """
    failures = 0
    while not stop.is_set():
        try:
            return discover_feeds(fetcher, settings.manifest_url, settings.language)
        except FeedFetchError as error:
            failures += 1
            delay = backoff_seconds(
                failures,
                settings.backoff_base_seconds,
                settings.backoff_max_seconds,
            )
            logger.warning("Manifest unavailable (%s), retrying in %ds", error, delay)
            stop.wait(delay)
    return []


def _resume_from_history(
    feeds: list[FeedDescriptor],
    history: SnapshotHistory,
    detector: ChangeDetector,
) -> None:
    """Load the last stored snapshot of each feed into the change detector.

    Args:
        feeds: The feeds being collected.
        history: Source of previously stored snapshots.
        detector: Change detector to prepare.
    """
    # An unchanged feed must not be stored again just because the collector restarted.
    for feed in feeds:
        snapshot = history.latest(feed.name)
        if snapshot is not None:
            detector.mark_stored(snapshot)
            logger.info("%s: resuming after %s", feed.name, snapshot.fetched_at.isoformat())


def main() -> None:
    """Build the collector from the environment and poll until a stop signal."""
    settings = Settings.from_env(os.environ)
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    stop = threading.Event()
    for signal_number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signal_number, lambda *_: stop.set())

    fetcher = HttpFeedFetcher(
        timeout_seconds=settings.http_timeout_seconds,
        user_agent=settings.user_agent,
        max_response_bytes=settings.max_response_bytes,
    )
    feeds = _discover_until_available(fetcher, settings, stop)
    logger.info("Discovered %d feeds: %s", len(feeds), ", ".join(f.name for f in feeds))

    sink = GzipJsonlSink(settings.output_dir)
    detector = DataHashChangeDetector()
    _resume_from_history(feeds, GzipJsonlHistory(settings.output_dir), detector)
    timing = PollTiming(
        min_poll_seconds=settings.min_poll_seconds,
        backoff_base_seconds=settings.backoff_base_seconds,
        backoff_max_seconds=settings.backoff_max_seconds,
    )
    threads = [
        threading.Thread(
            target=FeedPoller(feed, fetcher, sink, detector, timing, stop).run,
            name=feed.name,
        )
        for feed in feeds
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    logger.info("Stopped cleanly")


if __name__ == "__main__":
    main()
