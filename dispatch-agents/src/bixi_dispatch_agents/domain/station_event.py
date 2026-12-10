"""One bike taken from or returned to a station during a replay."""

from dataclasses import dataclass

DEPARTURE = "departure"
ARRIVAL = "arrival"


@dataclass(frozen=True)
class StationEvent:
    """A trip's start or end, at the minute it happens in the replay window.

    Attributes:
        minute: Minutes since the start of the window.
        station_id: The station.
        direction: DEPARTURE when a bike is taken, ARRIVAL when one is returned.
        trip_id: The trip both events belong to, or None when unknown.
    """

    minute: int
    station_id: str
    direction: str
    trip_id: str | None = None
