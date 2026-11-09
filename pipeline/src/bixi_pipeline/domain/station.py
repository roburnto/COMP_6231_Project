"""A BIXI station from the live feed."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Station:
    """Reference details for one station.

    Attributes:
        station_id: Station ID from the feed.
        name: Station name.
        latitude: Latitude in degrees.
        longitude: Longitude in degrees.
        capacity: Total docks, if the feed reports it.
    """

    station_id: str
    name: str
    latitude: float
    longitude: float
    capacity: int | None
