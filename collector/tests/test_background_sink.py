"""Tests for BackgroundSink."""

import threading
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

from bixi_collector.adapters.background_sink import BackgroundSink
from bixi_collector.domain.snapshot import Snapshot

START = datetime(2026, 11, 10, tzinfo=UTC)


def _snapshot(index: int) -> Snapshot:
    """Build a snapshot identified by its fetch time."""
    return Snapshot("station_status", START + timedelta(seconds=index), {"data": {}})


def test_writes_queued_snapshots_in_order() -> None:
    """Every queued snapshot reaches the sink before close returns."""
    inner = Mock()
    sink = BackgroundSink(lambda: inner, capacity=8)

    for index in range(3):
        sink.write(_snapshot(index))
    sink.close(timeout_seconds=5)

    assert [c.args[0] for c in inner.write.call_args_list] == [_snapshot(i) for i in range(3)]


def test_failed_build_is_retried_on_the_next_snapshot() -> None:
    """A cluster that is down at first is connected to once it is reachable."""
    inner = Mock()
    factory = Mock(side_effect=[ConnectionError("no hosts"), inner])
    sink = BackgroundSink(factory, capacity=8)

    sink.write(_snapshot(0))
    sink.write(_snapshot(1))
    sink.close(timeout_seconds=5)

    assert factory.call_count == 2
    inner.write.assert_called_once_with(_snapshot(1))


def test_write_failures_do_not_stop_the_thread() -> None:
    """A failed write is logged and the next snapshot is still written."""
    inner = Mock()
    inner.write.side_effect = [TimeoutError("slow"), None]
    sink = BackgroundSink(lambda: inner, capacity=8)

    sink.write(_snapshot(0))
    sink.write(_snapshot(1))
    sink.close(timeout_seconds=5)

    assert inner.write.call_count == 2


def test_write_returns_while_the_sink_is_blocked_and_drops_the_oldest() -> None:
    """A stalled cluster never blocks the caller, and only the newest snapshots are kept."""
    release = threading.Event()
    started = threading.Event()
    written: list[Snapshot] = []

    def slow_write(snapshot: Snapshot) -> None:
        """Block on the first snapshot until released."""
        started.set()
        release.wait(5)
        written.append(snapshot)

    inner = Mock()
    inner.write.side_effect = slow_write
    sink = BackgroundSink(lambda: inner, capacity=2)

    sink.write(_snapshot(0))
    started.wait(5)
    for index in range(1, 5):
        sink.write(_snapshot(index))
    release.set()
    sink.close(timeout_seconds=5)

    assert written == [_snapshot(0), _snapshot(3), _snapshot(4)]
