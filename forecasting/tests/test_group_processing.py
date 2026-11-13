"""Tests for the training and test split of a station group."""

from datetime import date

import numpy as np

from bixi_forecasting.domain.evaluation_split import EvaluationSplit
from bixi_forecasting.services.feature_building import AVERAGE_COLUMNS
from bixi_forecasting.services.group_processing import process_group
from bixi_forecasting.services.hour_calendar import HourCalendar

HOUR = 3_600
SPLIT = EvaluationSplit.from_dates(date(2026, 7, 27), date(2026, 8, 1), date(2026, 8, 3))


def _run(counts: dict, parts: int = 2):
    """Process two stations over the test split."""
    calendar = HourCalendar(SPLIT.train_start, SPLIT.test_end)
    stations = [("a", 0), ("b", 1)]
    demand = {"a": [(0, 8, 1.0, 1.0)]}
    return process_group(stations, counts, demand, calendar, SPLIT, parts)


def test_test_period_starts_exactly_at_the_split() -> None:
    """The last training hour and the first test hour fall on opposite sides."""
    counts = {
        "a": {
            SPLIT.train_start: (1, 0),
            SPLIT.test_start - HOUR: (2, 0),
            SPLIT.test_start: (5, 0),
            SPLIT.test_end - HOUR: (1, 1),
        }
    }
    pieces, result = _run(counts)

    train_labels = np.concatenate([piece.labels for piece in pieces])
    assert result.train_rows == 5 * 24
    assert len(result.test) == 2 * 24
    assert train_labels[:, 0].sum() == 3
    assert result.test.labels[:, 0].sum() == 6
    assert result.count_rows == 4
    assert result.demand_rows == 1


def test_averages_use_only_training_hours() -> None:
    """A busy test month cannot change the averages used as a feature and a baseline."""
    quiet = {"a": {SPLIT.train_start: (1, 0), SPLIT.test_end - HOUR: (1, 0)}}
    busy = {"a": {**quiet["a"], SPLIT.test_start: (500, 500)}}
    _, quiet_result = _run(quiet)
    _, busy_result = _run(busy)

    assert np.array_equal(quiet_result.averages["a"], busy_result.averages["a"])
    assert np.array_equal(
        quiet_result.test.features[:, AVERAGE_COLUMNS[0]],
        busy_result.test.features[:, AVERAGE_COLUMNS[0]],
    )


def test_training_rows_are_dealt_evenly_between_workers() -> None:
    """Every worker gets rows from every station, and no row is lost."""
    counts = {
        "a": {SPLIT.train_start: (1, 0), SPLIT.test_end - HOUR: (1, 0)},
        "b": {SPLIT.train_start: (0, 1), SPLIT.test_end - HOUR: (0, 1)},
    }
    pieces, result = _run(counts, parts=3)

    assert sum(len(piece) for piece in pieces) == result.train_rows
    assert max(len(p) for p in pieces) - min(len(p) for p in pieces) <= 1
    for piece in pieces:
        assert set(piece.features[:, 0].tolist()) == {0.0, 1.0}


def test_station_without_counts_still_gets_averages() -> None:
    """A station with no trips has zero averages and no rows."""
    pieces, result = _run({"a": {SPLIT.train_start: (1, 0)}})

    assert result.averages["b"].sum() == 0
    assert set(np.concatenate([p.features[:, 0] for p in pieces]).tolist()) == {0.0}
