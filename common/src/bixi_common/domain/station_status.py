"""A station's latest reported state."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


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

    @classmethod
    def from_row(cls, row: Any) -> "StationStatus":
        """Convert a station_status_latest row.

        Args:
            row: The row, with naive UTC timestamps as the driver returns them.

        Returns:
            The station's state. A flag the feed left out counts as in service.
        """
        reported_at = row.reported_at
        if reported_at is not None and reported_at.tzinfo is None:
            reported_at = reported_at.replace(tzinfo=UTC)
        return cls(
            bikes_available=row.bikes_available or 0,
            docks_available=row.docks_available or 0,
            is_installed=row.is_installed is not False,
            is_renting=row.is_renting is not False,
            is_returning=row.is_returning is not False,
            reported_at=reported_at,
        )
