"""Building training and test rows for a group of stations."""

from collections.abc import Mapping, Sequence

import numpy as np

from bixi_forecasting.domain.evaluation_split import EvaluationSplit
from bixi_forecasting.domain.group_result import GroupResult
from bixi_forecasting.domain.labelled_rows import LabelledRows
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

# A station counts as open for the test period if it had a trip in the last week of training.
RECENT_DAYS = 7


def process_group(
    stations: Sequence[tuple[str, int]],
    counts: Mapping[str, Mapping[int, tuple[int, int]]],
    demand: Mapping[str, Sequence[tuple[int, int, float, float]]],
    calendar: HourCalendar,
    split: EvaluationSplit,
    parts: int,
) -> tuple[list[LabelledRows], GroupResult]:
    """Fill zeros, average the training period and build rows for each station.

    Everything except the test labels comes from training hours. The training season
    and averages ignore the test period, and the test rows are every test hour of each
    station that was active at the end of training, whatever happened in the test period.

    Args:
        stations: Station IDs with their category numbers.
        counts: Each station's hourly counts, keyed by hour start.
        demand: Each station's station_hourly_demand rows.
        calendar: Hours from the start of training to the end of the test period.
        split: Where training stops and testing starts.
        parts: Number of training workers to deal the training rows between.

    Returns:
        The training rows dealt into parts, and the group's other results.
    """
    in_train = (calendar.hours >= split.train_start) & (calendar.hours < split.test_start)
    test_positions = np.flatnonzero(
        (calendar.hours >= split.test_start) & (calendar.hours < split.test_end)
    )
    width = len(FEATURE_NAMES)
    train: list[LabelledRows] = [LabelledRows.empty(width)]
    test: list[LabelledRows] = [LabelledRows.empty(width)]
    test_stored: list[np.ndarray] = [np.empty((0, 2))]
    averages: dict[str, np.ndarray] = {}
    for station_id, index in stations:
        dense = dense_counts(calendar, counts.get(station_id, {}))
        active = active_mask(calendar, dense, in_train)
        averages[station_id] = weekday_hour_average(calendar, dense, active)
        positions = np.flatnonzero(active)
        rows = feature_rows(index, calendar, positions, averages[station_id])
        train.append(LabelledRows(rows, dense[positions]))
        if active_before(calendar, dense, split.test_start, RECENT_DAYS):
            rows = feature_rows(index, calendar, test_positions, averages[station_id])
            test.append(LabelledRows(rows, dense[test_positions]))
            stored = stored_averages(demand.get(station_id, ()))
            test_stored.append(stored[calendar.slots[test_positions]])
    training = LabelledRows.concat(train)
    result = GroupResult(
        test=LabelledRows.concat(test),
        test_stored=np.concatenate(test_stored),
        averages=averages,
        count_rows=sum(len(counts.get(station_id, {})) for station_id, _ in stations),
        demand_rows=sum(len(demand.get(station_id, ())) for station_id, _ in stations),
        train_rows=len(training),
    )
    return training.interleave(parts), result
