"""Tests for GzipJsonlHistory."""

import gzip
from datetime import UTC, datetime
from pathlib import Path

from bixi_collector.adapters.gzip_jsonl_history import GzipJsonlHistory
from bixi_collector.adapters.gzip_jsonl_sink import GzipJsonlSink
from bixi_collector.domain.snapshot import Snapshot


def _snapshot(hour: int, value: int) -> Snapshot:
    """Build a snapshot fetched during the given hour."""
    fetched_at = datetime(2026, 11, 9, hour, 0, tzinfo=UTC)
    return Snapshot("feed", fetched_at, {"data": {"value": value}})


def test_returns_none_for_a_feed_with_no_files(tmp_path: Path) -> None:
    """A feed with nothing stored has no latest snapshot."""
    assert GzipJsonlHistory(tmp_path).latest("feed") is None


def test_returns_the_newest_snapshot_across_files(tmp_path: Path) -> None:
    """The last snapshot in the newest hourly file is returned."""
    sink = GzipJsonlSink(tmp_path)
    sink.write(_snapshot(9, 1))
    sink.write(_snapshot(16, 2))
    sink.write(_snapshot(16, 3))

    latest = GzipJsonlHistory(tmp_path).latest("feed")

    assert latest is not None
    assert latest.payload["data"] == {"value": 3}


def test_ignores_a_torn_final_write(tmp_path: Path) -> None:
    """A partial final write falls back to the last complete snapshot."""
    GzipJsonlSink(tmp_path).write(_snapshot(16, 1))
    path = tmp_path / "feed" / "date=2026-11-09" / "hour=16.jsonl.gz"
    with path.open("ab") as handle:
        handle.write(gzip.compress(b'{"torn":true}\n')[:9])

    latest = GzipJsonlHistory(tmp_path).latest("feed")

    assert latest is not None
    assert latest.payload["data"] == {"value": 1}


def test_snapshots_reads_every_file_in_order(tmp_path: Path) -> None:
    """All stored snapshots come back oldest first, across hourly files."""
    sink = GzipJsonlSink(tmp_path)
    for hour, value in ((16, 3), (9, 1), (9, 2)):
        sink.write(_snapshot(hour, value))

    snapshots = list(GzipJsonlHistory(tmp_path).snapshots("feed"))

    assert [s.payload["data"]["value"] for s in snapshots] == [1, 2, 3]


def test_snapshots_keeps_only_the_requested_range(tmp_path: Path) -> None:
    """The start is inclusive and the end exclusive."""
    sink = GzipJsonlSink(tmp_path)
    for hour in (8, 9, 10, 11):
        sink.write(_snapshot(hour, hour))

    snapshots = GzipJsonlHistory(tmp_path).snapshots(
        "feed",
        start=datetime(2026, 11, 9, 9, tzinfo=UTC),
        end=datetime(2026, 11, 9, 11, tzinfo=UTC),
    )

    assert [s.payload["data"]["value"] for s in snapshots] == [9, 10]


def test_snapshots_skips_a_torn_final_write(tmp_path: Path) -> None:
    """A partial member at the end of a file is ignored."""
    GzipJsonlSink(tmp_path).write(_snapshot(16, 1))
    path = tmp_path / "feed" / "date=2026-11-09" / "hour=16.jsonl.gz"
    with path.open("ab") as handle:
        handle.write(gzip.compress(b'{"torn":true}\n')[:9])

    snapshots = list(GzipJsonlHistory(tmp_path).snapshots("feed"))

    assert [s.payload["data"]["value"] for s in snapshots] == [1]


def test_an_hour_split_between_nodes_reads_back_in_fetch_order(tmp_path: Path) -> None:
    """When the collector role moves mid-hour, both nodes' files are merged by fetch time."""
    first = GzipJsonlSink(tmp_path, "node-1")
    second = GzipJsonlSink(tmp_path, "node-2")
    base = datetime(2026, 11, 9, 16, 0, tzinfo=UTC)
    for minute, sink in ((5, first), (10, first), (20, second), (30, second)):
        sink.write(Snapshot("feed", base.replace(minute=minute), {"data": {"value": minute}}))
    # A plain file from before the cluster, in an earlier hour, still reads first.
    GzipJsonlSink(tmp_path).write(_snapshot(9, 1))

    history = GzipJsonlHistory(tmp_path)
    snapshots = list(history.snapshots("feed"))
    latest = history.latest("feed")

    assert (tmp_path / "feed" / "date=2026-11-09" / "hour=16.node=node-2.jsonl.gz").exists()
    assert [s.payload["data"]["value"] for s in snapshots] == [1, 5, 10, 20, 30]
    assert latest is not None and latest.payload["data"] == {"value": 30}
