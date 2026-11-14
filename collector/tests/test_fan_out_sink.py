"""Tests for FanOutSink."""

from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from bixi_collector.adapters.fan_out_sink import FanOutSink
from bixi_collector.domain.snapshot import Snapshot

SNAPSHOT = Snapshot("station_status", datetime(2026, 11, 10, tzinfo=UTC), {"data": {}})


def test_writes_to_every_sink() -> None:
    """The primary and each secondary receive the snapshot."""
    primary, secondary = Mock(), Mock()

    FanOutSink(primary, [secondary]).write(SNAPSHOT)

    primary.write.assert_called_once_with(SNAPSHOT)
    secondary.write.assert_called_once_with(SNAPSHOT)


def test_secondary_failure_does_not_fail_the_write() -> None:
    """A Cassandra failure is logged, and the raw file write still counts as stored."""
    primary, broken, healthy = Mock(), Mock(), Mock()
    broken.write.side_effect = ConnectionError("cluster down")

    FanOutSink(primary, [broken, healthy]).write(SNAPSHOT)

    primary.write.assert_called_once_with(SNAPSHOT)
    healthy.write.assert_called_once_with(SNAPSHOT)


def test_primary_failure_propagates_before_secondaries() -> None:
    """A failed file write raises so the poller retries, and nothing else is written."""
    primary, secondary = Mock(), Mock()
    primary.write.side_effect = OSError("disk full")

    with pytest.raises(OSError):
        FanOutSink(primary, [secondary]).write(SNAPSHOT)

    secondary.write.assert_not_called()
