"""Tests for zero filling, active seasons, averages and feature rows."""

from datetime import UTC, date, datetime

import numpy as np

from bixi_forecasting.services.feature_building import (
    FEATURE_NAMES,
    active_before,
    active_mask,
    dense_counts,
    feature_rows,
    stored_averages,
    weekday_hour_average,
)
from bixi_forecasting.services.hour_calendar import HourCalendar
from bixi_forecasting.services.montreal_time import local_midnight

HOUR = 3_600


def _calendar(first: date, days: int) -> HourCalendar:
    """Build a calendar of whole local days."""
    start = local_midnight(first)
    return HourCalendar(start, start + days * 24 * HOUR)


def test_missing_hours_are_filled_with_zeros() -> None:
    """Absent hours become zero, and hours outside the calendar are ignored."""
    calendar = _calendar(date(2025, 6, 2), 1)
    start = int(calendar.hours[0])
    dense = dense_counts(calendar, {start + 2 * HOUR: (3, 1), start - HOUR: (9, 9)})

    assert dense.shape == (24, 2)
    assert dense[2].tolist() == [3, 1]
    assert dense.sum() == 4


def test_active_season_runs_from_first_to_last_trip_day_in_each_year() -> None:
    """Quiet days inside the season count, days before the first trip do not."""
    calendar = _calendar(date(2025, 6, 1), 10)
    start = int(calendar.hours[0])
    counts = {start + (2 * 24 + 8) * HOUR: (1, 0), start + (5 * 24 + 9) * HOUR: (0, 2)}
    mask = active_mask(calendar, dense_counts(calendar, counts), np.ones(len(calendar), dtype=bool))

    active_days = sorted({int(day) for day in calendar.day_numbers[mask]})
    assert active_days == list(range(date(2025, 6, 3).toordinal(), date(2025, 6, 7).toordinal()))


def test_active_season_is_separate_for_each_year() -> None:
    """A winter gap between two seasons is not filled."""
    start = local_midnight(date(2025, 12, 31))
    calendar = HourCalendar(start, start + 3 * 24 * HOUR)
    counts = {start + 10 * HOUR: (1, 0), start + (2 * 24 + 10) * HOUR: (1, 0)}
    mask = active_mask(calendar, dense_counts(calendar, counts), np.ones(len(calendar), dtype=bool))

    assert mask[:24].all()
    assert not mask[24:48].any()
    assert mask[48:].all()


def test_station_with_no_trips_has_no_active_hours() -> None:
    """A station without trips contributes no rows."""
    calendar = _calendar(date(2025, 6, 2), 1)

    assert not active_mask(
        calendar, dense_counts(calendar, {}), np.ones(len(calendar), dtype=bool)
    ).any()


def test_weekday_hour_average_counts_zero_hours_and_ignores_unmasked_hours() -> None:
    """Two Mondays at 08:00 with 4 and 0 trips average to 2, and masked-out hours are ignored."""
    calendar = _calendar(date(2025, 6, 2), 15)
    start = int(calendar.hours[0])
    counts = {start + 8 * HOUR: (4, 2), start + (14 * 24 + 8) * HOUR: (100, 100)}
    dense = dense_counts(calendar, counts)
    training = calendar.hours < start + 14 * 24 * HOUR
    averages = weekday_hour_average(calendar, dense, training)

    assert averages.shape == (168, 2)
    assert averages[8].tolist() == [2.0, 1.0]
    assert averages[9].tolist() == [0.0, 0.0]


def test_stored_averages_are_arranged_by_slot() -> None:
    """Tuesday 17:00 lands in slot 41, and missing slots are zero."""
    averages = stored_averages([(1, 17, 2.5, 3.0)])

    assert averages[41].tolist() == [2.5, 3.0]
    assert averages.sum() == 5.5


def test_feature_rows_follow_the_feature_order() -> None:
    """Each row holds the station, local time fields and the training averages."""
    start = int(datetime(2026, 8, 3, 12, tzinfo=UTC).timestamp())
    calendar = HourCalendar(start, start + 2 * HOUR)
    averages = np.zeros((168, 2))
    averages[8] = (1.5, 0.5)
    rows = feature_rows(7, calendar, np.array([0]), averages)

    assert rows.shape == (1, len(FEATURE_NAMES))
    assert rows.dtype == np.float32
    assert rows[0].tolist() == [7, 0, 8, 215, 1.5, 0.5]


def test_active_season_ignores_trips_outside_the_given_hours() -> None:
    """Trips after the training hours cannot extend or start a season."""
    calendar = _calendar(date(2025, 6, 1), 10)
    start = int(calendar.hours[0])
    training = calendar.hours < start + 5 * 24 * HOUR
    counts = {start + 8 * HOUR: (1, 0), start + (8 * 24 + 8) * HOUR: (5, 5)}
    mask = active_mask(calendar, dense_counts(calendar, counts), training)

    assert mask[:24].all()
    assert not mask[24:].any()


def test_active_before_looks_only_at_the_days_before_the_moment() -> None:
    """A trip in the last week counts, a trip after the moment does not."""
    calendar = _calendar(date(2025, 6, 1), 20)
    start = int(calendar.hours[0])
    end = start + 10 * 24 * HOUR
    recent = dense_counts(calendar, {end - 2 * 24 * HOUR: (1, 0)})
    later = dense_counts(calendar, {end + HOUR: (9, 9)})
    old = dense_counts(calendar, {start: (1, 0)})

    assert active_before(calendar, recent, end, 7)
    assert not active_before(calendar, later, end, 7)
    assert not active_before(calendar, old, end, 7)
