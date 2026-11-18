"""Tests for the shared environment parsing."""

from datetime import UTC, datetime

import pytest

from bixi_common.env_values import contact_points, deployment, positive_int, utc_time


def test_contact_points_ignore_blanks() -> None:
    """Spaces and empty entries are dropped, and an unset variable gives no points."""
    assert contact_points({"CASSANDRA_CONTACT_POINTS": " cassandra-1, ,cassandra-2 "}) == (
        "cassandra-1",
        "cassandra-2",
    )
    assert contact_points({}) == ()


def test_deployment_defaults_to_one_device_and_rejects_others() -> None:
    """Reports say one device unless laptops is set, and nothing else is accepted."""
    assert deployment({}) == "one-device"
    assert deployment({"BIXI_DEPLOYMENT": "laptops"}) == "laptops"
    with pytest.raises(ValueError):
        deployment({"BIXI_DEPLOYMENT": "cloud"})


def test_positive_int_uses_the_default_and_rejects_bad_values() -> None:
    """A blank value falls back to the default, and zero or text is an error."""
    assert positive_int({"N": ""}, "N", 7) == 7
    assert positive_int({"N": "3"}, "N", 7) == 3
    for raw in ("0", "lots"):
        with pytest.raises(ValueError):
            positive_int({"N": raw}, "N", 7)


def test_utc_time_assumes_utc_without_an_offset() -> None:
    """A naive time is UTC, and an offset is converted."""
    assert utc_time({"T": "2026-11-13T20:30"}, "T") == datetime(2026, 11, 13, 20, 30, tzinfo=UTC)
    assert utc_time({"T": "2026-11-13T15:30-05:00"}, "T") == datetime(
        2026, 11, 13, 20, 30, tzinfo=UTC
    )
    assert utc_time({}, "T") is None
