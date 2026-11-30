"""One alert BIXI publishes in its system_alerts feed."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class SystemAlert:
    """One row of system_alerts.

    Attributes:
        alert_id: The feed's alert identifier.
        type: GBFS alert type, such as STATION_CLOSURE, if given.
        station_ids: Stations the alert names, empty for a system-wide alert.
        summary: Short title, if given.
        starts_at: Earliest start of the alert's time windows, if any.
        ends_at: Latest end of the alert's time windows, if any.
    """

    alert_id: str
    type: str | None
    station_ids: frozenset[str]
    summary: str | None
    starts_at: datetime | None
    ends_at: datetime | None

    def active_at(self, moment: datetime) -> bool:
        """Whether the alert applies at a time. An alert without windows always applies.

        Args:
            moment: UTC time to check.

        Returns:
            Whether the moment falls inside the alert's windows.
        """
        if self.starts_at is not None and moment < self.starts_at:
            return False
        return self.ends_at is None or moment <= self.ends_at

    def to_dict(self) -> dict[str, Any]:
        """Convert the alert to JSON-compatible values for a tool result.

        Returns:
            The alert's fields, with times in ISO format.
        """
        return {
            "alert_id": self.alert_id,
            "type": self.type,
            "station_ids": sorted(self.station_ids),
            "summary": self.summary,
            "starts_at": self.starts_at.isoformat() if self.starts_at else None,
            "ends_at": self.ends_at.isoformat() if self.ends_at else None,
        }
