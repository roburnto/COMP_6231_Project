"""Tests for BoardSettings."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from bixi_dispatch_board.settings import BoardSettings


def test_defaults() -> None:
    """Only the contact points are required, and the forecast hour follows the clock."""
    settings = BoardSettings.from_env({"CASSANDRA_CONTACT_POINTS": "cassandra-1, cassandra-2"})

    assert settings.contact_points == ("cassandra-1", "cassandra-2")
    assert (settings.port, settings.refresh_seconds, settings.top) == (8080, 10, 25)
    assert settings.results_dir == Path("/results/task-2")
    assert settings.deployment == "one-device"
    assert settings.forecast_hour is None
    assert settings.cluster_refresh_seconds == 2


def test_a_fixed_forecast_hour_is_rounded_down_in_utc() -> None:
    """A Montreal time with an offset becomes the start of its UTC hour."""
    settings = BoardSettings.from_env(
        {"CASSANDRA_CONTACT_POINTS": "a", "BOARD_FORECAST_HOUR": "2026-11-13T15:45:00-05:00"}
    )

    assert settings.forecast_hour == datetime(2026, 11, 13, 20, tzinfo=UTC)


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"CASSANDRA_CONTACT_POINTS": " , "},
        {"CASSANDRA_CONTACT_POINTS": "a", "BIXI_DEPLOYMENT": "cloud"},
        {"CASSANDRA_CONTACT_POINTS": "a", "BOARD_TOP": "0"},
        {"CASSANDRA_CONTACT_POINTS": "a", "BOARD_FORECAST_HOUR": "tomorrow"},
    ],
)
def test_rejects_invalid_settings(env: dict[str, str]) -> None:
    """Missing contact points and bad values stop the board at start-up.

    Args:
        env: The environment to read.
    """
    with pytest.raises(ValueError):
        BoardSettings.from_env(env)
