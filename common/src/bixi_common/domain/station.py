"""A station's fixed details."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Station:
    """One station from the stations table.

    Attributes:
        station_id: The feed's station ID.
        name: The station's name.
        arrondissement: The borough most trips at the station belong to, if known.
        latitude: The station's latitude, if read.
        longitude: The station's longitude, if read.
    """

    station_id: str
    name: str
    arrondissement: str | None
    latitude: float | None = None
    longitude: float | None = None
