"""A station's latest reported state."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class StationStatus:
    """One row of station_status_latest.

    Attributes:
        bikes_available: Bikes that can be rented now.
        docks_available: Empty docks that can take a bike now.
        is_installed: Whether the station is installed.
        is_renting: Whether the station rents bikes.
        is_returning: Whether the station accepts returns.
        reported_at: The feed's last_reported time for the station, in UTC.
    """

    bikes_available: int
    docks_available: int
    is_installed: bool
    is_renting: bool
    is_returning: bool
    reported_at: datetime | None

    @property
    def in_service(self) -> bool:
        """Whether the station is installed, renting and accepting returns."""
        return self.is_installed and self.is_renting and self.is_returning
