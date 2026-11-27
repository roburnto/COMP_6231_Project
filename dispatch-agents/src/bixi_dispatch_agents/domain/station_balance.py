"""Bikes a station still needs, or can still spare, after its zone's own moves."""

from dataclasses import dataclass

BIKES = "bikes"
DOCKS = "docks"


@dataclass(frozen=True)
class StationBalance:
    """What is left at one station once the zone's own plan is carried out.

    Attributes:
        station_id: The station.
        kind: "bikes" if bikes are short or spare, "docks" if docks are.
        bikes: Bikes needed to bring the station to its target, or that it can give or take
            without passing its target.
    """

    station_id: str
    kind: str
    bikes: int
