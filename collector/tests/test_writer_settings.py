"""Tests for WriterSettings, ReplaySettings and how the collector loads them."""

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bixi_collector.__main__ import _live_writer_settings
from bixi_collector.replay_settings import ReplaySettings
from bixi_collector.writer_settings import WriterSettings


def test_cassandra_is_disabled_without_contact_points() -> None:
    """The collector keeps its file-only behaviour when the variable is unset or blank."""
    assert WriterSettings.from_env({}) is None
    assert WriterSettings.from_env({"CASSANDRA_CONTACT_POINTS": " , "}) is None


def test_reads_contact_points_and_defaults() -> None:
    """Contact points come only from the environment, with the cluster's defaults."""
    settings = WriterSettings.from_env({"CASSANDRA_CONTACT_POINTS": "cassandra-1, cassandra-2"})

    assert settings is not None
    assert settings.contact_points == ("cassandra-1", "cassandra-2")
    assert (settings.local_dc, settings.keyspace) == ("dc1", "bixi")
    assert settings.results_dir == Path("/results/task-2")
    assert settings.deployment == "one-device"


def test_rejects_an_unknown_deployment() -> None:
    """Reports must say one device or laptops."""
    with pytest.raises(ValueError):
        WriterSettings.from_env({"CASSANDRA_CONTACT_POINTS": "a", "BIXI_DEPLOYMENT": "cloud"})


def test_replay_range_is_read_as_utc() -> None:
    """Times without an offset are UTC, matching the recorded files."""
    settings = ReplaySettings.from_env(
        {"REPLAY_SPEED": "60", "REPLAY_START": "2026-11-10T12:00", "REPLAY_END": "2026-11-10T13"}
    )

    assert settings.speed == 60
    assert settings.start == datetime(2026, 11, 10, 12, tzinfo=UTC)
    assert settings.end == datetime(2026, 11, 10, 13, tzinfo=UTC)


def test_replay_rejects_an_empty_range() -> None:
    """An end before the start is an error, not an empty replay."""
    with pytest.raises(ValueError):
        ReplaySettings.from_env({"REPLAY_START": "2026-11-10T13", "REPLAY_END": "2026-11-10T12"})


def test_collector_disables_the_writer_on_an_invalid_setting() -> None:
    """A bad Cassandra setting turns the writer off instead of stopping raw recording."""
    env = {"CASSANDRA_CONTACT_POINTS": "cassandra-1", "CASSANDRA_WRITE_CONCURRENCY": "lots"}

    assert _live_writer_settings(env) is None
    assert _live_writer_settings({"CASSANDRA_CONTACT_POINTS": "cassandra-1"}) is not None


def test_collector_starts_without_loading_the_driver() -> None:
    """Importing the collector's entry point never imports the Cassandra driver."""
    code = "import sys, bixi_collector.__main__; print('cassandra' in sys.modules)"

    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == "False"
