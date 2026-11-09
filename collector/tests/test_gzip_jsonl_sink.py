"""Tests for GzipJsonlSink."""

import gzip
import json
from datetime import UTC, datetime
from pathlib import Path

from bixi_collector.adapters.gzip_jsonl_sink import GzipJsonlSink
from bixi_collector.domain.snapshot import Snapshot

FETCHED_AT = datetime(2026, 11, 9, 16, 0, tzinfo=UTC)


def _snapshot(value: int) -> Snapshot:
    """Build a snapshot holding one value."""
    return Snapshot("feed", FETCHED_AT, {"data": {"value": value}, "ttl": 10})


def _stored_path(root: Path) -> Path:
    """Return the hourly file that test snapshots are written to."""
    return root / "feed" / "date=2026-11-09" / "hour=16.jsonl.gz"


def _stored_values(path: Path) -> list[int]:
    """Read back the values stored in a file."""
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return [json.loads(line)["payload"]["data"]["value"] for line in handle]


def test_appends_snapshots_to_the_hourly_partition(tmp_path: Path) -> None:
    """Snapshots from the same hour share one file, in write order."""
    sink = GzipJsonlSink(tmp_path)

    sink.write(_snapshot(1))
    sink.write(_snapshot(2))

    assert _stored_values(_stored_path(tmp_path)) == [1, 2]


def test_repairs_a_torn_write_so_later_lines_stay_readable(tmp_path: Path) -> None:
    """A partial final write is removed before the next append."""
    GzipJsonlSink(tmp_path).write(_snapshot(1))
    path = _stored_path(tmp_path)
    with path.open("ab") as handle:
        handle.write(gzip.compress(b'{"torn":true}\n')[:9])

    GzipJsonlSink(tmp_path).write(_snapshot(2))

    assert _stored_values(path) == [1, 2]
