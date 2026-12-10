"""Building model inputs and output rows for the forecast window."""

import math
from collections.abc import Mapping, Sequence
from datetime import datetime

import numpy as np

from bixi_forecasting.domain.forecast_row import ForecastRow
from bixi_forecasting.services.feature_building import feature_rows
from bixi_forecasting.services.hour_calendar import HourCalendar
from bixi_forecasting.services.montreal_time import (
    SECONDS_PER_HOUR,
    ZONE,
    hour_floor,
    utc_hour,
)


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


def ranges_calendar(ranges: Sequence[tuple[datetime, datetime]]) -> HourCalendar:
    """Choose the hours that overlap some chosen ranges, such as the replayed windows.

    Args:
        ranges: Start and end of each range, read as Montreal local time when naive. An
            hour is included when it starts before a range's end and ends after its start.

    Returns:
        The calendar of every such hour, each once, in time order.

    Raises:
        ValueError: If a range ends at or before its start.
    """
    hours: list[int] = []
    for start, end in ranges:
        first, last = (
            (moment if moment.tzinfo else moment.replace(tzinfo=ZONE)).timestamp()
            for moment in (start, end)
        )
        if last <= first:
            raise ValueError(f"the range {start} to {end} is empty")
        hours.extend(range(hour_floor(start), math.ceil(last), SECONDS_PER_HOUR))
    return HourCalendar.of_hours(hours)


def forecast_features(
    calendar: HourCalendar,
    stations: Sequence[tuple[str, int]],
    averages: Mapping[str, np.ndarray],
) -> np.ndarray:
    """Build model inputs for every station and window hour.

    Args:
        calendar: The forecast window.
        stations: Station IDs with their category numbers.
        averages: Each station's training-period averages by slot.

    Returns:
        Rows ordered by station, then hour.
    """
    positions = np.arange(len(calendar))
    return np.concatenate(
        [
            feature_rows(index, calendar, positions, averages[station_id])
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
