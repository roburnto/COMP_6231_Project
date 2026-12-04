"""What one zone's holder last saw of its zone, for lending trucks between zones."""

import math
from dataclasses import dataclass
from datetime import datetime

_EARTH_RADIUS_KM = 6371.0


@dataclass(frozen=True)
class ZoneNeed:
    """How busy a zone is, as its holder last planned it.

    Attributes:
        zone: The zone.
        trucks: Trucks the zone has this hour, after loans.
        at_risk: Stations projected to run out of bikes or docks within the hour.
        unserved: Stations at risk that the zone's own moves left short.
        reported_at: UTC time of the plan.
        latitude: Latitude of the zone's centre, or None if not known.
        longitude: Longitude of the zone's centre, or None if not known.
    """

    zone: str
    trucks: int
    at_risk: int
    unserved: int
    reported_at: datetime
    latitude: float | None = None
    longitude: float | None = None

    def distance_km(self, other: "ZoneNeed") -> float | None:
        """Great-circle distance between two zones' centres.

        Args:
            other: The other zone.

        Returns:
            The distance in kilometres, or None if either centre is not known.
        """
        points = (self.latitude, self.longitude, other.latitude, other.longitude)
        if any(value is None for value in points):
            return None
        lat1, lon1, lat2, lon2 = (math.radians(value) for value in points)
        h = (
            math.sin((lat2 - lat1) / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
        )
        return 2 * _EARTH_RADIUS_KM * math.asin(math.sqrt(h))
