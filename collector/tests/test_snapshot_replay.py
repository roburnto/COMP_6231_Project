"""Tests for SnapshotReplay."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

from bixi_collector.domain.snapshot import Snapshot
from bixi_collector.services.snapshot_replay import SnapshotReplay

START = datetime(2026, 11, 10, 17, tzinfo=UTC)


def _snapshots(*offsets: int) -> list[Snapshot]:
    """Build snapshots fetched the given number of seconds after START."""
    return [Snapshot("station_status", START + timedelta(seconds=s), {"data": {}}) for s in offsets]


def _archive(snapshots: list[Snapshot]) -> Mock:
    """Build an archive that returns the given snapshots."""
    archive = Mock()
    archive.snapshots.return_value = iter(snapshots)
    return archive


class _FakeTime:
    """A clock that only moves when slept."""

    def __init__(self) -> None:
        """Start at zero with no sleeps."""
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        """Return the current time."""
        return self.now

    def sleep(self, seconds: float) -> None:
        """Advance the time."""
        self.sleeps.append(seconds)
        self.now += seconds


def test_writes_every_snapshot_in_order_and_passes_the_range() -> None:
    """All snapshots reach the sink, and the time range is passed to the archive."""
    snapshots = _snapshots(0, 10, 20)
    archive, sink = _archive(snapshots), Mock()
    end = START + timedelta(hours=1)

    replay = SnapshotReplay(archive, sink, speed=0)
    replay.run("station_status", START, end)

    archive.snapshots.assert_called_once_with("station_status", START, end)
    assert [c.args[0] for c in sink.write.call_args_list] == snapshots
    assert (replay.snapshots, replay.first_fetched_at, replay.last_fetched_at) == (
        3,
        snapshots[0].fetched_at,
        snapshots[-1].fetched_at,
    )


def test_speed_zero_never_sleeps() -> None:
    """As-fast-as-possible replay does not wait between snapshots."""
    fake = _FakeTime()

    SnapshotReplay(_archive(_snapshots(0, 60)), Mock(), 0, fake.clock, fake.sleep).run(
        "station_status", None, None
    )

    assert fake.sleeps == []


def test_speed_factor_scales_the_recorded_gaps() -> None:
    """At 10 times speed, a 60 second gap takes 6 seconds."""
    fake = _FakeTime()

    SnapshotReplay(_archive(_snapshots(0, 60, 90)), Mock(), 10, fake.clock, fake.sleep).run(
        "station_status", None, None
    )

    assert fake.sleeps == [6.0, 3.0]


def test_failed_snapshots_are_counted_and_skipped() -> None:
    """A failing write does not end the replay."""
    sink = Mock()
    sink.write.side_effect = [ConnectionError("down"), None]

    replay = SnapshotReplay(_archive(_snapshots(0, 10)), sink, speed=0)
    replay.run("station_status", None, None)

    assert (replay.snapshots, replay.failed_snapshots) == (2, 1)
