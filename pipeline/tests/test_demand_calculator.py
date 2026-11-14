"""Tests for DemandCalculator."""

from datetime import UTC, datetime

from bixi_pipeline.services.demand_calculator import DemandCalculator

# 2026-07-06 is a Monday, and 12:00 UTC is 08:00 in Montreal.
MONDAY_8AM = int(datetime(2026, 7, 6, 12, tzinfo=UTC).timestamp())
WEEK_SECONDS = 7 * 24 * 3_600


def _calculator(weeks: int) -> DemandCalculator:
    """Build a calculator covering whole weeks from the Monday above."""
    return DemandCalculator(MONDAY_8AM, MONDAY_8AM + weeks * WEEK_SECONDS, "America/Montreal")


def _slot(rows: list, weekday: int, hour: int):
    """Find the row for one weekday and hour."""
    return next(r for r in rows if (r.weekday, r.hour) == (weekday, hour))


def test_hours_without_trips_lower_the_average() -> None:
    """Two weeks with trips in only one gives half the count."""
    row = _slot(_calculator(2).averages({MONDAY_8AM: [4, 2]}), 0, 8)

    assert (row.avg_departures, row.avg_arrivals) == (2.0, 1.0)


def test_every_weekday_and_hour_gets_a_row() -> None:
    """A full week produces all 168 slots, including empty ones."""
    assert len(_calculator(1).averages({})) == 168


def test_counts_outside_the_window_are_ignored() -> None:
    """An hour after the window does not affect the averages."""
    outside = MONDAY_8AM + WEEK_SECONDS

    assert _slot(_calculator(1).averages({outside: [9, 9]}), 0, 8).avg_departures == 0.0


def test_slots_combine_local_weekday_and_hour() -> None:
    """An hour in the window maps to weekday * 24 + hour, and others to None."""
    calculator = _calculator(1)

    assert calculator.slot_of(MONDAY_8AM) == 8
    assert calculator.slot_of(MONDAY_8AM + 26 * 3_600) == 24 + 10
    assert calculator.slot_of(MONDAY_8AM + WEEK_SECONDS) is None


def test_flows_share_the_demand_denominator() -> None:
    """Flows from one slot divide by the same occurrences as departures."""
    calculator = _calculator(2)
    slot = calculator.slot_of(MONDAY_8AM)

    rows = calculator.flow_averages({"2": {slot: 3}, "3": {slot: 1}})

    departures = _slot(calculator.averages({MONDAY_8AM: [4, 0]}), 0, 8).avg_departures
    assert [(r.destination_station_id, r.avg_trips) for r in rows] == [("2", 1.5), ("3", 0.5)]
    assert sum(r.avg_trips for r in rows) == departures
    assert (rows[0].weekday, rows[0].hour) == (0, 8)
