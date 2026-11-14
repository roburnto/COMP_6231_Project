"""One station's state taken from a station_status snapshot."""

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class StationStatusRow:
    """Values written to station_status_history and station_status_latest.

    Attributes:
        station_id: The feed's station identifier.
        reported_at: The station's last_reported time, or None if it is implausible.
        day: America/Montreal date of reported_at, or None with it.
        last_seen_at: UTC time the snapshot holding this row was fetched.
        bikes_available: Bikes available to rent.
        docks_available: Empty docks available for returns.
        is_installed: Whether the station is installed, if reported.
        is_renting: Whether the station is renting bikes, if reported.
        is_returning: Whether the station accepts returns, if reported.
    """

    station_id: str
    reported_at: datetime | None
    day: date | None
    last_seen_at: datetime
    bikes_available: int | None
    docks_available: int | None
    is_installed: bool | None
    is_renting: bool | None
    is_returning: bool | None
