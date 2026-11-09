"""Tests for FeedPoller."""

import threading
from datetime import UTC, datetime
from unittest.mock import Mock

from bixi_collector.adapters.data_hash_change_detector import DataHashChangeDetector
from bixi_collector.domain.feed_descriptor import FeedDescriptor
from bixi_collector.domain.poll_timing import PollTiming
from bixi_collector.domain.snapshot import Snapshot
from bixi_collector.services.feed_poller import FeedPoller

FEED = FeedDescriptor("feed", "https://example.test/feed.json")
NO_WAIT = PollTiming(min_poll_seconds=0, backoff_base_seconds=0, backoff_max_seconds=0)


def _snapshot(value: int) -> Snapshot:
    """Build a snapshot holding one value."""
    return Snapshot("feed", datetime(2026, 11, 9, tzinfo=UTC), {"data": {"value": value}})


def _run_until_exhausted(snapshots: list[Snapshot], sink: Mock) -> None:
    """Run a poller that stops after fetching every given snapshot."""
    stop = threading.Event()
    remaining = list(snapshots)

    def fetch(_: FeedDescriptor) -> Snapshot:
        """Return the next snapshot and stop after the last one."""
        snapshot = remaining.pop(0)
        if not remaining:
            stop.set()
        return snapshot

    fetcher = Mock()
    fetcher.fetch.side_effect = fetch
    FeedPoller(FEED, fetcher, sink, DataHashChangeDetector(), NO_WAIT, stop).run()


def test_stores_only_changed_snapshots() -> None:
    """A repeated snapshot is fetched but not stored."""
    sink = Mock()
    first, repeat, second = _snapshot(1), _snapshot(1), _snapshot(2)

    _run_until_exhausted([first, repeat, second], sink)

    assert [call.args[0] for call in sink.write.call_args_list] == [first, second]


def test_retries_a_snapshot_whose_write_failed() -> None:
    """A snapshot that failed to store still counts as changed on the next poll."""
    sink = Mock()
    sink.write.side_effect = [OSError("disk full"), None]

    _run_until_exhausted([_snapshot(1), _snapshot(1)], sink)

    assert sink.write.call_count == 2
