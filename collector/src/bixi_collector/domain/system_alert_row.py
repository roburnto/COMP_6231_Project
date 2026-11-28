"""One alert taken from a system_alerts snapshot."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class SystemAlertRow:
    """Values written to system_alerts.

    Attributes:
        alert_id: The feed's alert identifier.
        type: GBFS alert type, such as STATION_CLOSURE, if given.
        station_ids: Stations the alert names, empty for a system-wide alert.
        summary: Short title, if given.
        description: Longer text, if given.
        starts_at: Earliest start of the alert's time windows, if any.
        ends_at: Latest end of the alert's time windows, if any.
        last_updated: When BIXI last changed the alert, if given.
    """

    alert_id: str
    type: str | None
    station_ids: frozenset[str]
    summary: str | None
    description: str | None
    starts_at: datetime | None
    ends_at: datetime | None
    last_updated: datetime | None
