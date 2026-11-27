"""A station's state at the end of the forecast hour if nothing is moved."""

from dataclasses import dataclass

from bixi_common.domain.station import Station


@dataclass(frozen=True)
class Projection:
    """One station projected to the end of the forecast hour.

    Attributes:
        station: The station.
        bikes: Bikes available now.
        docks: Docks free now.
        projected_bikes: Bikes now plus forecast arrivals minus forecast departures.
        projected_docks: Docks now minus that net change.
        target: Half of the station's bikes plus docks.
        empty_risk: Whether fewer bikes than the risk threshold are projected.
        full_risk: Whether fewer docks than the risk threshold are projected.
    """

    station: Station
    bikes: int
    docks: int
    projected_bikes: float
    projected_docks: float
    target: int
    empty_risk: bool
    full_risk: bool
