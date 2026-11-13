"""One row of station_demand_forecast."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ForecastRow:
    """Predicted demand for one station and hour.

    Attributes:
        station_id: The station.
        forecast_hour: Start of the hour in UTC. With the station, it is the row's key.
        predicted_departures: Expected departures in the hour.
        predicted_arrivals: Expected arrivals in the hour.
    """

    station_id: str
    forecast_hour: datetime
    predicted_departures: float
    predicted_arrivals: float
