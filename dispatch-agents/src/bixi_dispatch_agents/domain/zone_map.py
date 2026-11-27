"""Which zone each station belongs to."""

import math
import unicodedata
from collections.abc import Iterable, Mapping, Sequence

from bixi_common.domain.station import Station

# Zones are groups of neighbouring arrondissements and cities, sized so each holds roughly
# 100 to 180 of the 1,113 stations.
ZONES: Mapping[str, tuple[str, ...]] = {
    "downtown": ("Ville-Marie", "Westmount"),
    "plateau": ("Le Plateau-Mont-Royal", "Outremont"),
    "rosemont-villeray": (
        "Rosemont - La Petite-Patrie",
        "Villeray - Saint-Michel - Parc-Extension",
    ),
    "east": (
        "Mercier - Hochelaga-Maisonneuve",
        "Ahuntsic-Cartierville",
        "Montréal-Nord",
        "Saint-Léonard",
        "Anjou",
        "Rivière-des-Prairies - Pointe-aux-Trembles",
        "Montréal-Est",
    ),
    "southwest": ("Le Sud-Ouest", "Verdun", "LaSalle", "Lachine", "Dorval", "Montréal-Ouest"),
    "west": (
        "Côte-des-Neiges - Notre-Dame-de-Grâce",
        "Saint-Laurent",
        "Mont-Royal",
        "Pierrefonds - Roxboro",
        "Dollard-des-Ormeaux",
        "L'Île-Bizard - Sainte-Geneviève",
    ),
    "laval-north": (
        "Laval",
        "Saint-Eustache",
        "Deux-Montagnes",
        "Sainte-Thérèse",
        "Sainte-Marthe-sur-le-Lac",
        "Boisbriand",
        "Terrebonne",
    ),
    "south-shore": ("Longueuil", "Boucherville", "Sainte-Julie", "Chambly", "Saint-Lambert"),
    "sherbrooke": ("Sherbrooke",),
}


class ZoneMap:
    """Assigns every station to one zone, by arrondissement or else by its nearest neighbour."""

    def __init__(self, zones: Mapping[str, Sequence[str]] = ZONES) -> None:
        """Index the zones by normalized arrondissement name.

        Args:
            zones: Arrondissement names for each zone.
        """
        self._zone_names = tuple(zones)
        self._by_arrondissement = {
            self._key(arrondissement): zone
            for zone, arrondissements in zones.items()
            for arrondissement in arrondissements
        }

    @property
    def zone_names(self) -> tuple[str, ...]:
        """Every zone, in a fixed order."""
        return self._zone_names

    def assign(self, stations: Iterable[Station]) -> dict[str, tuple[Station, ...]]:
        """Group stations into zones.

        A station whose arrondissement is missing or unknown joins the zone of the nearest
        station that has a known one. A station with neither is left out.

        Args:
            stations: Every station.

        Returns:
            The stations of each zone, with every zone present even if empty.
        """
        groups: dict[str, list[Station]] = {zone: [] for zone in self._zone_names}
        known: list[tuple[Station, str]] = []
        unknown: list[Station] = []
        for station in stations:
            zone = self._by_arrondissement.get(self._key(station.arrondissement or ""))
            if zone is None:
                unknown.append(station)
            else:
                groups[zone].append(station)
                known.append((station, zone))
        located = [(s, z) for s, z in known if s.latitude is not None and s.longitude is not None]
        for station in unknown:
            zone = self._nearest_zone(station, located)
            if zone is not None:
                groups[zone].append(station)
        return {
            zone: tuple(sorted(members, key=lambda s: s.station_id))
            for zone, members in groups.items()
        }

    @staticmethod
    def _nearest_zone(station: Station, located: Sequence[tuple[Station, str]]) -> str | None:
        """Find the zone of the nearest station with a known zone.

        Args:
            station: The station to place.
            located: Stations with a zone and coordinates.

        Returns:
            The nearest station's zone, or None if the station or every candidate lacks
            coordinates.
        """
        if station.latitude is None or station.longitude is None or not located:
            return None
        # Squared degrees with longitude scaled by latitude are enough to rank nearby stations.
        scale = math.cos(math.radians(station.latitude))
        _, zone = min(
            located,
            key=lambda item: (
                (item[0].latitude - station.latitude) ** 2
                + ((item[0].longitude - station.longitude) * scale) ** 2
            ),
        )
        return zone

    @staticmethod
    def _key(name: str) -> str:
        """Normalize an arrondissement name, so dashes, accents and spacing do not matter.

        Args:
            name: The name as the trip data spells it.

        Returns:
            Lowercase ASCII letters and digits only.
        """
        ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
        return "".join(char for char in ascii_name.lower() if char.isalnum())
