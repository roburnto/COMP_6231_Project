"""Average trips between two stations for one weekday and hour."""

from dataclasses import dataclass


@dataclass(frozen=True)
class FlowRow:
    """Average trips from one origin to one destination in a local weekday and hour.

    Attributes:
        weekday: Local weekday of the trip start, where 0 is Monday.
        hour: Local hour of the trip start.
        destination_station_id: Station where the trips ended.
        avg_trips: Average trips per occurrence of that weekday and hour.
    """

    weekday: int
    hour: int
    destination_station_id: str
    avg_trips: float
