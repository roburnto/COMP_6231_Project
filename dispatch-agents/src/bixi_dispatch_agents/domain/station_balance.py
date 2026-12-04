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
        bikes_now: Bikes at the station now, or None if not known.
        docks_now: Free docks at the station now, or None if not known.
        net_hour: Forecast arrivals minus departures this hour, or None if not known.
    """

    station_id: str
    kind: str
    bikes: int
    bikes_now: int | None = None
    docks_now: int | None = None
    net_hour: float | None = None
