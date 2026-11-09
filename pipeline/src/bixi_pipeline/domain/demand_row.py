"""Average demand for one weekday and hour."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DemandRow:
    """A station's average demand in one local weekday and hour.

    Attributes:
        weekday: Local weekday, where 0 is Monday.
        hour: Local hour of the day.
        avg_departures: Average departures per occurrence of that hour.
        avg_arrivals: Average arrivals per occurrence of that hour.
    """

    weekday: int
    hour: int
    avg_departures: float
    avg_arrivals: float
