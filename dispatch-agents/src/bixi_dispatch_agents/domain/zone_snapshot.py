"""A zone's bikes at one moment, to spot a demand surge later."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ZoneSnapshot:
    """Each station's bikes and forecast net arrivals when the snapshot was taken.

    Attributes:
        taken_at: UTC time of the snapshot.
        bikes: Bikes available at each station.
        net_per_hour: Forecast arrivals minus departures per hour at each station.
    """

    taken_at: datetime
    bikes: Mapping[str, int]
    net_per_hour: Mapping[str, float]
