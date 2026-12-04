"""Tests for Montreal local time across daylight saving changes."""

from datetime import UTC, date, datetime

from bixi_forecasting.services.hour_calendar import HourCalendar
from bixi_forecasting.services.montreal_time import hour_floor, local_midnight


def test_local_midnight_follows_the_seasonal_offset() -> None:
    """Midnight is 05:00 UTC in winter and 04:00 UTC in summer."""
    assert datetime.fromtimestamp(local_midnight(date(2026, 1, 15)), UTC).hour == 5
    assert datetime.fromtimestamp(local_midnight(date(2026, 8, 1)), UTC).hour == 4


def test_naive_moments_are_read_as_montreal_time() -> None:
    """A naive start is local, while an aware one keeps its own zone."""
    naive = hour_floor(datetime(2026, 11, 13, 8, 42))
    aware = hour_floor(datetime(2026, 11, 13, 13, 42, tzinfo=UTC))

    assert naive == aware == int(datetime(2026, 11, 13, 13, tzinfo=UTC).timestamp())


def test_calendar_skips_the_missing_spring_hour() -> None:
    """On 9 March 2025, local time jumps from 01:00 to 03:00."""
    start = int(datetime(2025, 3, 9, 5, tzinfo=UTC).timestamp())
    calendar = HourCalendar(start, start + 4 * 3_600)

    assert calendar.local_hours.tolist() == [0, 1, 3, 4]
    assert calendar.weekdays.tolist() == [6, 6, 6, 6]
    assert calendar.days_of_year.tolist() == [68, 68, 68, 68]


def test_calendar_slots_combine_weekday_and_hour() -> None:
    """A Monday 17:00 in summer falls in slot 17, and positions map back to hours."""
    start = int(datetime(2026, 8, 3, 21, tzinfo=UTC).timestamp())
    calendar = HourCalendar(start, start + 2 * 3_600)

    assert calendar.slots.tolist() == [17, 18]
    assert calendar.position(start + 3_600) == 1
    assert calendar.position(start + 2 * 3_600) is None
    assert calendar.position(start + 60) is None


def test_calendar_of_chosen_hours_sorts_drops_repeats_and_finds_positions() -> None:
    """Hours that are not consecutive keep their own fields and positions."""
    start = int(datetime(2026, 8, 3, 21, tzinfo=UTC).timestamp())
    later = start + 30 * 3_600
    calendar = HourCalendar.of_hours([later, start, later])

    assert calendar.hours.tolist() == [start, later]
    assert calendar.slots.tolist() == [17, 24 + 23]
    assert calendar.position(later) == 1
    assert calendar.position(start + 3_600) is None
