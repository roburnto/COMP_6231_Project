"""Tests for the forecast window and the keys of forecast rows."""

from datetime import UTC, datetime

import numpy as np
import pytest

from bixi_forecasting.services.feature_building import FEATURE_NAMES
from bixi_forecasting.services.forecast_building import (
    forecast_calendar,
    forecast_features,
    forecast_rows,
    ranges_calendar,
)
from bixi_forecasting.services.montreal_time import ZONE

NOW = datetime(2026, 11, 13, 15, 42, 10, tzinfo=UTC)
STATIONS = [("a", 0), ("b", 1)]
AVERAGES = {"a": np.zeros((168, 2)), "b": np.ones((168, 2))}


def test_default_window_starts_at_the_current_hour() -> None:
    """The window covers the next 24 hours from the start of the current hour."""
    calendar = forecast_calendar(NOW, None, 24)

    assert len(calendar) == 24
    assert datetime.fromtimestamp(int(calendar.hours[0]), UTC) == datetime(
        2026, 11, 13, 15, tzinfo=UTC
    )
    assert calendar.local_hours[0] == 10


def test_configured_start_is_montreal_local_time() -> None:
    """A naive configured start of 07:30 means 07:00 in Montreal."""
    calendar = forecast_calendar(NOW, datetime(2026, 7, 6, 7, 30), 3)

    assert calendar.local_hours.tolist() == [7, 8, 9]
    assert datetime.fromtimestamp(int(calendar.hours[0]), UTC).hour == 11


def test_rows_cover_every_station_and_hour_with_utc_keys() -> None:
    """Rows are keyed by station and UTC hour start, so a rerun writes the same keys."""
    calendar = forecast_calendar(NOW, None, 3)
    features = forecast_features(calendar, STATIONS, AVERAGES)
    predictions = np.array([1.0, -0.5, 2.0, 3.0, 4.0, 5.0])
    rows = forecast_rows(calendar, STATIONS, predictions, predictions)
    again = forecast_rows(forecast_calendar(NOW, None, 3), STATIONS, predictions, predictions)

    assert features.shape == (6, len(FEATURE_NAMES))
    assert features[:, 0].tolist() == [0, 0, 0, 1, 1, 1]
    assert [(r.station_id, r.forecast_hour) for r in rows] == [
        (r.station_id, r.forecast_hour) for r in again
    ]
    assert len({(r.station_id, r.forecast_hour) for r in rows}) == 6
    assert rows[1].forecast_hour == datetime(2026, 11, 13, 16, tzinfo=UTC)
    assert rows[1].predicted_departures == 0.0
    assert rows[3].station_id == "b"
    assert rows[3].predicted_arrivals == 3.0


def test_ranges_forecast_only_the_hours_they_overlap() -> None:
    """A morning and a night ending at 23:59 give their own hours, with a shared hour once."""
    calendar = ranges_calendar(
        [
            (datetime(2026, 8, 18, 6), datetime(2026, 8, 18, 10)),
            (datetime(2026, 8, 18, 9), datetime(2026, 8, 18, 10, 30)),
            (datetime(2026, 7, 2, 19), datetime(2026, 7, 2, 23, 59)),
        ]
    )
    local = [datetime.fromtimestamp(int(h), UTC).astimezone(ZONE) for h in calendar.hours]

    assert [(m.month, m.day, m.hour) for m in local] == [
        (7, 2, 19),
        (7, 2, 20),
        (7, 2, 21),
        (7, 2, 22),
        (7, 2, 23),
        (8, 18, 6),
        (8, 18, 7),
        (8, 18, 8),
        (8, 18, 9),
        (8, 18, 10),
    ]
    rows = forecast_rows(
        calendar,
        STATIONS,
        np.arange(2 * len(calendar), dtype=float),
        np.zeros(2 * len(calendar)),
    )
    assert forecast_features(calendar, STATIONS, AVERAGES).shape == (20, len(FEATURE_NAMES))
    assert len({(r.station_id, r.forecast_hour) for r in rows}) == 20


def test_an_empty_range_is_refused() -> None:
    """A range that ends where it starts is a mistake, not zero hours."""
    with pytest.raises(ValueError, match="empty"):
        ranges_calendar([(datetime(2026, 8, 18, 6), datetime(2026, 8, 18, 6))])
