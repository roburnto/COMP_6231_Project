"""One departure or arrival at a station."""

from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID


@dataclass(frozen=True)
class TripEvent:
    """A row of station_trips_by_day.

    Attributes:
        station_id: Station where the event happened.
        day: Local date of the event in Montreal.
        event_time: UTC time of the event.
        trip_id: Deterministic ID shared by the trip's two events.
        direction: Either "departure" or "arrival".
        other_station_id: Station at the trip's other end, if known.
        duration_sec: Trip duration in seconds, if known.
    """

    station_id: str
    day: date
    event_time: datetime
    trip_id: UUID
    direction: str
    other_station_id: str | None
    duration_sec: int | None
