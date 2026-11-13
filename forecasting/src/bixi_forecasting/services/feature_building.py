"""Turning one station's hourly counts into model rows.

Counts are held as hour start in epoch seconds, then (departures, arrivals).
Hours with no trips are absent from Cassandra, so they are filled with zeros,
but only on days inside the station's active season. The season is worked out
from training hours alone, so the test period cannot shape the training rows.
"""

from collections.abc import Mapping, Sequence

import numpy as np

from bixi_forecasting.services.hour_calendar import HourCalendar

FEATURE_NAMES = (
    "station",
    "weekday",
    "hour",
    "day_of_year",
    "avg_departures",
    "avg_arrivals",
)
STATION_FEATURE = 0
# Column of the training-period average for each target, which is also the baseline.
AVERAGE_COLUMNS = (4, 5)
TARGETS = ("departures", "arrivals")
SLOTS = 7 * 24
_SECONDS_PER_DAY = 86_400


def dense_counts(calendar: HourCalendar, counts: Mapping[int, tuple[int, int]]) -> np.ndarray:
    """Lay a station's counts out over every hour of the calendar.

    Args:
        calendar: The hours to cover.
        counts: Departures and arrivals keyed by hour start. Hours outside the calendar
            are ignored.

    Returns:
        An array shaped (hours, 2), with zero where no trips were recorded.
    """
    dense = np.zeros((len(calendar), 2), dtype=np.float32)
    for hour, (departures, arrivals) in counts.items():
        position = calendar.position(hour)
        if position is not None:
            dense[position] = (departures, arrivals)
    return dense


def active_mask(calendar: HourCalendar, dense: np.ndarray, within: np.ndarray) -> np.ndarray:
    """Mark the hours inside the station's active season, looking only at some hours.

    The season runs, in each local calendar year, from the first to the last day on
    which the station had a trip within the given hours, so hours when the station was
    closed for winter are not counted as zero demand. Trips outside those hours, such
    as in the test period, have no effect.

    Args:
        calendar: The hours covered.
        dense: The station's counts from dense_counts.
        within: The hours that may be looked at and marked, such as training hours.

    Returns:
        A boolean array with one value per hour, false everywhere outside within.
    """
    mask = np.zeros(len(calendar), dtype=bool)
    busy = (dense.sum(axis=1) > 0) & within
    for year in np.unique(calendar.years[busy]):
        days = calendar.day_numbers[busy & (calendar.years == year)]
        mask |= (
            (calendar.years == year)
            & (calendar.day_numbers >= days.min())
            & (calendar.day_numbers <= days.max())
        )
    return mask & within


def active_before(calendar: HourCalendar, dense: np.ndarray, end: int, days: int) -> bool:
    """Check whether a station had a trip in the days just before a moment.

    Args:
        calendar: The hours covered.
        dense: The station's counts from dense_counts.
        end: The moment, in epoch seconds. Hours from it onward are ignored.
        days: How many days before the moment to look at.

    Returns:
        True if any hour in that span had a trip.
    """
    recent = (calendar.hours >= end - days * _SECONDS_PER_DAY) & (calendar.hours < end)
    return bool((dense.sum(axis=1)[recent] > 0).any())


def weekday_hour_average(calendar: HourCalendar, dense: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Average a station's counts by local weekday and hour.

    Args:
        calendar: The hours covered.
        dense: The station's counts from dense_counts.
        mask: The hours to average over, such as active training hours.

    Returns:
        An array shaped (168, 2), indexed by weekday * 24 + hour, with zero for slots
        that never occur in the mask.
    """
    slots = calendar.slots[mask]
    occurrences = np.bincount(slots, minlength=SLOTS).astype(np.float64)
    averages = np.zeros((SLOTS, 2), dtype=np.float64)
    for column in range(2):
        totals = np.bincount(slots, weights=dense[mask, column], minlength=SLOTS)
        np.divide(totals, occurrences, out=averages[:, column], where=occurrences > 0)
    return averages


def stored_averages(rows: Sequence[tuple[int, int, float, float]]) -> np.ndarray:
    """Arrange station_hourly_demand rows by slot, for an informational baseline only.

    Args:
        rows: Weekday, hour, average departures and average arrivals for one station.

    Returns:
        An array shaped (168, 2), with zero for slots that have no row.
    """
    averages = np.zeros((SLOTS, 2), dtype=np.float64)
    for weekday, hour, departures, arrivals in rows:
        averages[weekday * 24 + hour] = (departures, arrivals)
    return averages


def feature_rows(
    station_index: int,
    calendar: HourCalendar,
    positions: np.ndarray,
    averages: np.ndarray,
) -> np.ndarray:
    """Build the model inputs for some of a station's hours.

    Args:
        station_index: The station's category number.
        calendar: The hours covered.
        positions: Indexes into the calendar of the hours wanted.
        averages: The station's training-period averages by slot.

    Returns:
        An array shaped (len(positions), len(FEATURE_NAMES)).
    """
    slots = calendar.slots[positions]
    return np.column_stack(
        [
            np.full(len(positions), station_index),
            calendar.weekdays[positions],
            calendar.local_hours[positions],
            calendar.days_of_year[positions],
            averages[slots],
        ]
    ).astype(np.float32)
