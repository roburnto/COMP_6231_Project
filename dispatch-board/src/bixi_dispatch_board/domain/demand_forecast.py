"""A station's forecast demand for one hour."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DemandForecast:
    """One row of station_demand_forecast.

    Attributes:
        departures: Predicted bikes taken from the station during the hour.
        arrivals: Predicted bikes returned to the station during the hour.
    """

    departures: float
    arrivals: float
