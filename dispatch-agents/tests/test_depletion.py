"""Tests for minutes_until_empty."""

from bixi_dispatch_agents.domain.depletion import minutes_until_empty


def test_minutes_follow_the_forecast_rate() -> None:
    """Three bikes falling by six an hour run out in thirty minutes."""
    assert minutes_until_empty(3, -6.0) == 30


def test_none_when_it_does_not_run_out_within_the_hour() -> None:
    """A rising or slowly falling count gives no estimate."""
    assert minutes_until_empty(3, 2.0) is None
    assert minutes_until_empty(20, -2.0) is None


def test_zero_when_already_empty() -> None:
    """A count at zero is empty now."""
    assert minutes_until_empty(0, 1.0) == 0
