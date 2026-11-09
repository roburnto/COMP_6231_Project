"""Matching trip endpoints to current stations."""

import math
import unicodedata
from collections.abc import Sequence

from bixi_pipeline.domain.station import Station

_EARTH_RADIUS_METRES = 6_371_000.0
_MAX_MATCH_METRES = 100.0


def _normalize(name: str) -> str:
    """Reduce a name to lowercase letters and digits without accents.

    Args:
        name: The station name.

    Returns:
        The normalized name.
    """
    decomposed = unicodedata.normalize("NFD", name)
    return "".join(
        char.lower() for char in decomposed if unicodedata.category(char) != "Mn" and char.isalnum()
    )


def _distance_metres(lat_a: float, lon_a: float, lat_b: float, lon_b: float) -> float:
    """Calculate the great-circle distance between two points.

    Args:
        lat_a: Latitude of the first point.
        lon_a: Longitude of the first point.
        lat_b: Latitude of the second point.
        lon_b: Longitude of the second point.

    Returns:
        The distance in metres.
    """
    phi_a, phi_b = math.radians(lat_a), math.radians(lat_b)
    half_dlat = math.radians(lat_b - lat_a) / 2
    half_dlon = math.radians(lon_b - lon_a) / 2
    chord = math.sin(half_dlat) ** 2 + math.cos(phi_a) * math.cos(phi_b) * math.sin(half_dlon) ** 2
    return 2 * _EARTH_RADIUS_METRES * math.asin(math.sqrt(chord))


class StationMatcher:
    """Finds the current station for a trip endpoint."""

    def __init__(self, stations: Sequence[Station]) -> None:
        """Index the stations.

        Args:
            stations: The current stations.
        """
        self._stations = list(stations)
        self._by_name = {station.name: station.station_id for station in stations}
        self._by_normalized = {_normalize(s.name): s.station_id for s in stations}
        self._cache: dict[tuple[str, str, str], str | None] = {}

    def match(self, name: str, latitude: str, longitude: str) -> str | None:
        """Match an endpoint by exact name, normalized name, then distance.

        Args:
            name: Station name from the CSV.
            latitude: Latitude text from the CSV.
            longitude: Longitude text from the CSV.

        Returns:
            The station ID, or None if nothing matches.
        """
        key = (name, latitude, longitude)
        if key not in self._cache:
            self._cache[key] = self._resolve(name, latitude, longitude)
        return self._cache[key]

    def _resolve(self, name: str, latitude: str, longitude: str) -> str | None:
        """Apply the matching rules to an endpoint not seen before.

        Args:
            name: Station name from the CSV.
            latitude: Latitude text from the CSV.
            longitude: Longitude text from the CSV.

        Returns:
            The station ID, or None if nothing matches.
        """
        if not name.strip():
            return None
        if name in self._by_name:
            return self._by_name[name]
        normalized = self._by_normalized.get(_normalize(name))
        if normalized is not None:
            return normalized
        return self._nearest(latitude, longitude)

    def _nearest(self, latitude: str, longitude: str) -> str | None:
        """Find the closest station within the distance limit.

        Args:
            latitude: Latitude text from the CSV.
            longitude: Longitude text from the CSV.

        Returns:
            The station ID, or None if coordinates are unusable or too far.
        """
        try:
            lat, lon = float(latitude), float(longitude)
        except ValueError:
            return None
        closest = min(
            self._stations,
            key=lambda s: _distance_metres(lat, lon, s.latitude, s.longitude),
            default=None,
        )
        if closest is None:
            return None
        distance = _distance_metres(lat, lon, closest.latitude, closest.longitude)
        return closest.station_id if distance <= _MAX_MATCH_METRES else None
