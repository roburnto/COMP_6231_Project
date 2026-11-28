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


def test_polls_only_while_active_and_resumes_from_history() -> None:
    """A node on standby does not poll, and on gaining the role skips what was already stored."""
    stop = threading.Event()
    active = threading.Event()
    stored = _snapshot(1)
    history = Mock()
    history.latest.return_value = stored
    sink = Mock()
    fetched: list[Snapshot] = [_snapshot(1), _snapshot(2)]

    def fetch(_: FeedDescriptor) -> Snapshot:
        """Return the next snapshot and stop after the last one."""
        snapshot = fetched.pop(0)
        if not fetched:
            stop.set()
        return snapshot

    fetcher = Mock()
    fetcher.fetch.side_effect = fetch
    poller = FeedPoller(
        FEED, fetcher, sink, DataHashChangeDetector(), NO_WAIT, stop, history, active
    )
    thread = threading.Thread(target=poller.run)
    thread.start()
    thread.join(0.2)
    assert fetcher.fetch.call_count == 0

    active.set()
    thread.join(5)

    history.latest.assert_called_once_with("feed")
    assert [call.args[0].payload for call in sink.write.call_args_list] == [{"data": {"value": 2}}]


def test_resume_brings_the_database_up_to_the_last_recording() -> None:
    """On gaining the role, the newest stored snapshot goes to the resume sink only."""
    stop = threading.Event()
    stored = _snapshot(1)
    history = Mock()
    history.latest.return_value = stored
    sink, resume_sink = Mock(), Mock()

    def fetch(_: FeedDescriptor) -> Snapshot:
        """Return the unchanged snapshot once, then stop."""
        stop.set()
        return _snapshot(1)

    fetcher = Mock()
    fetcher.fetch.side_effect = fetch
    FeedPoller(
        FEED, fetcher, sink, DataHashChangeDetector(), NO_WAIT, stop, history, None, resume_sink
    ).run()

    resume_sink.write.assert_called_once_with(stored)
    sink.write.assert_not_called()
