"""One ranked row of the board."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class StationRisk:
    """A station's state and where it is heading over the forecast hour.

    Attributes:
        station_id: The feed's station ID.
        name: The station's name.
        arrondissement: The station's borough, if known.
        bikes_available: Bikes available now.
        docks_available: Docks available now.
        predicted_departures: Forecast departures for the hour, zero without a forecast.
        predicted_arrivals: Forecast arrivals for the hour, zero without a forecast.
        projected_bikes: Bikes expected at the end of the hour.
        projected_docks: Docks expected at the end of the hour.
        kind: "empty" if the station is running out of bikes, otherwise "full".
        forecast_missing: Whether no forecast was stored for the station and hour.
        latitude: The station's latitude, for the map, if known.
        longitude: The station's longitude, for the map, if known.
    """

    station_id: str
    name: str
    arrondissement: str | None
    bikes_available: int
    docks_available: int
    predicted_departures: float
    predicted_arrivals: float
    projected_bikes: float
    projected_docks: float
    kind: str
    forecast_missing: bool
    latitude: float | None = None
    longitude: float | None = None

    @property
    def score(self) -> float:
        """The smaller projection, so a lower score means a station closer to empty or full."""
        return min(self.projected_bikes, self.projected_docks)

    def to_dict(self) -> dict[str, Any]:
        """Convert the row to JSON-compatible values.

        Returns:
            The row, with projections rounded to one decimal.
        """
        return {
            "station_id": self.station_id,
            "name": self.name,
            "arrondissement": self.arrondissement,
            "bikes_available": self.bikes_available,
            "docks_available": self.docks_available,
            "predicted_departures": round(self.predicted_departures, 2),
            "predicted_arrivals": round(self.predicted_arrivals, 2),
            "projected_bikes": round(self.projected_bikes, 1),
            "projected_docks": round(self.projected_docks, 1),
            "kind": self.kind,
            "forecast_missing": self.forecast_missing,
            "latitude": self.latitude,
            "longitude": self.longitude,
        }
