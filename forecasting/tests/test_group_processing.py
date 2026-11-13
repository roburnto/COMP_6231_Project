"""Tests for the training and test split of a station group, and that the test month cannot leak."""

from datetime import date

import numpy as np

from bixi_forecasting.domain.evaluation_split import EvaluationSplit
from bixi_forecasting.services.feature_building import FEATURE_NAMES
from bixi_forecasting.services.group_processing import process_group
from bixi_forecasting.services.hour_calendar import HourCalendar

HOUR = 3_600
DAY = 24 * HOUR
SPLIT = EvaluationSplit.from_dates(date(2026, 7, 27), date(2026, 8, 1), date(2026, 8, 3))


def _run(counts: dict, parts: int = 2):
    """Process two stations over the test split."""
    calendar = HourCalendar(SPLIT.train_start, SPLIT.test_end)
    stations = [("a", 0), ("b", 1)]
    demand = {"a": [(5, 0, 2.0, 3.0)]}
    return process_group(stations, counts, demand, calendar, SPLIT, parts)


def _training(pieces) -> tuple[np.ndarray, np.ndarray]:
    """Join the dealt training parts back together."""
    return (
        np.concatenate([piece.features for piece in pieces]),
        np.concatenate([piece.labels for piece in pieces]),
    )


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

    _, train_labels = _training(pieces)
    assert result.train_rows == 5 * 24
    assert len(result.test) == 2 * 24
    assert train_labels[:, 0].sum() == 3
    assert result.test.labels[:, 0].sum() == 6
    assert result.count_rows == 4
    assert result.demand_rows == 1


def test_august_counts_and_activity_cannot_change_training_or_test_rows() -> None:
    """Only the test labels may differ when August is busy, and new August stations are ignored.

    Station a last rode on 28 July, so its season must end there even though it is busy in
    August. Station b only appears in August, so it gets no rows at all.
    """
    july = {
        "a": {SPLIT.test_start - 4 * DAY + 8 * HOUR: (3, 1), SPLIT.test_start - 4 * DAY: (1, 0)}
    }
    august = {
        "a": {**july["a"], SPLIT.test_start: (500, 500), SPLIT.test_end - HOUR: (40, 40)},
        "b": {SPLIT.test_start + HOUR: (9, 9)},
    }
    quiet_pieces, quiet = _run(july)
    busy_pieces, busy = _run(august)

    for quiet_array, busy_array in zip(
        _training(quiet_pieces), _training(busy_pieces), strict=True
    ):
        assert np.array_equal(quiet_array, busy_array)
    assert quiet.train_rows == busy.train_rows == 24
    assert np.array_equal(quiet.test.features, busy.test.features)
    assert np.array_equal(quiet.test_stored, busy.test_stored)
    assert len(quiet.test) == len(busy.test) == 2 * 24
    assert set(busy.test.features[:, 0].tolist()) == {0.0}
    assert all(np.array_equal(quiet.averages[s], busy.averages[s]) for s in ("a", "b"))
    assert busy.test.labels.sum() > quiet.test.labels.sum() == 0


def test_station_open_at_the_end_of_training_is_tested_on_every_test_hour() -> None:
    """A quiet test period still gives one zero row per hour, so zero demand is scored."""
    pieces, result = _run({"a": {SPLIT.test_start - DAY: (1, 0)}})

    assert len(result.test) == 2 * 24
    assert result.test.labels.sum() == 0


def test_station_closed_before_the_last_training_week_is_not_tested() -> None:
    """A station whose last trip is more than a week before the split has no test rows."""
    split = EvaluationSplit.from_dates(date(2026, 7, 1), date(2026, 8, 1), date(2026, 8, 3))
    calendar = HourCalendar(split.train_start, split.test_end)
    counts = {"a": {split.train_start: (1, 0), split.test_start + HOUR: (4, 4)}}
    pieces, result = process_group([("a", 0)], counts, {}, calendar, split, 1)

    assert len(result.test) == 0
    assert result.train_rows == 24


def test_stored_averages_are_kept_out_of_the_features() -> None:
    """The stored-table averages are carried beside the test rows, never as model inputs."""
    pieces, result = _run({"a": {SPLIT.test_start - DAY: (1, 0)}})

    assert result.test.features.shape[1] == len(FEATURE_NAMES) == 6
    assert result.test_stored.shape == (len(result.test), 2)
    assert result.test_stored[0].tolist() == [2.0, 3.0]


def test_training_rows_are_dealt_evenly_between_workers() -> None:
    """Every worker gets rows from every station, and no row is lost."""
    counts = {
        "a": {SPLIT.train_start: (1, 0), SPLIT.test_start - HOUR: (1, 0)},
        "b": {SPLIT.train_start: (0, 1), SPLIT.test_start - HOUR: (0, 1)},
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
