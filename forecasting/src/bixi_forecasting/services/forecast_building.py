"""Building model inputs and output rows for the forecast window."""

from collections.abc import Mapping, Sequence
from datetime import datetime

import numpy as np

from bixi_forecasting.domain.forecast_row import ForecastRow
from bixi_forecasting.services.feature_building import feature_rows
from bixi_forecasting.services.hour_calendar import HourCalendar
from bixi_forecasting.services.montreal_time import SECONDS_PER_HOUR, hour_floor, utc_hour


def forecast_calendar(now: datetime, configured: datetime | None, hours: int) -> HourCalendar:
    """Choose the hours to forecast.

    Args:
        now: The current moment, used when no start is configured.
        configured: A chosen start, read as Montreal local time when naive.
        hours: Number of hours to forecast.

    Returns:
        The calendar of the window, starting at the hour that contains the start.
    """
    start = hour_floor(configured if configured is not None else now)
    return HourCalendar(start, start + hours * SECONDS_PER_HOUR)


def forecast_features(
    calendar: HourCalendar,
    stations: Sequence[tuple[str, int]],
    averages: Mapping[str, np.ndarray],
    stored: Mapping[str, np.ndarray],
) -> np.ndarray:
    """Build model inputs for every station and window hour.

    Args:
        calendar: The forecast window.
        stations: Station IDs with their category numbers.
        averages: Each station's training-period averages by slot.
        stored: Each station's station_hourly_demand averages by slot.

    Returns:
        Rows ordered by station, then hour.
    """
    positions = np.arange(len(calendar))
    return np.concatenate(
        [
            feature_rows(index, calendar, positions, averages[station_id], stored[station_id])
            for station_id, index in stations
        ]
    )


def forecast_rows(
    calendar: HourCalendar,
    stations: Sequence[tuple[str, int]],
    departures: np.ndarray,
    arrivals: np.ndarray,
) -> list[ForecastRow]:
    """Pair predictions with their station and hour keys.

    Args:
        calendar: The forecast window.
        stations: Station IDs, in the order used by forecast_features.
        departures: Predicted departures, ordered by station, then hour.
        arrivals: Predicted arrivals, in the same order.

    Returns:
        One row per station and hour, with negative predictions raised to zero.
    """
    keys = [(station_id, int(hour)) for station_id, _ in stations for hour in calendar.hours]
    return [
        ForecastRow(
            station_id=station_id,
            forecast_hour=utc_hour(hour),
            predicted_departures=max(0.0, float(departed)),
            predicted_arrivals=max(0.0, float(arrived)),
        )
        for (station_id, hour), departed, arrived in zip(keys, departures, arrivals, strict=True)
    ]
