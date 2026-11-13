"""Tests for the forecast window and the keys of forecast rows."""

from datetime import UTC, datetime

import numpy as np

from bixi_forecasting.services.feature_building import FEATURE_NAMES
from bixi_forecasting.services.forecast_building import (
    forecast_calendar,
    forecast_features,
    forecast_rows,
)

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
    features = forecast_features(calendar, STATIONS, AVERAGES, AVERAGES)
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
