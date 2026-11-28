"""Conversion of system_alerts snapshots into table rows."""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from bixi_collector.domain.snapshot import Snapshot
from bixi_collector.domain.system_alert_row import SystemAlertRow


def _time(value: Any) -> datetime | None:
    """Convert a GBFS timestamp to a UTC time.

    Args:
        value: The raw value, in Unix seconds.

    Returns:
        The time, or None if it is missing or not an integer.
    """
    # bool is a subclass of int, but is not a valid GBFS timestamp.
    if isinstance(value, int) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, UTC)
    return None


def _text(value: Any) -> str | None:
    """Return a value if it is a non-empty string.

    Args:
        value: The raw JSON value.

    Returns:
        The string, or None.
    """
    return value if isinstance(value, str) and value else None


def _row(alert: Mapping[str, Any]) -> SystemAlertRow | None:
    """Convert one alert entry into a row.

    Args:
        alert: One element of the feed's alerts list.

    Returns:
        The row, or None if the entry has no alert ID.
    """
    alert_id = alert.get("alert_id")
    if isinstance(alert_id, int) and not isinstance(alert_id, bool):
        alert_id = str(alert_id)
    if not isinstance(alert_id, str) or not alert_id:
        return None
    windows = [w for w in alert.get("times") or [] if isinstance(w, Mapping)]
    starts = [t for t in (_time(w.get("start")) for w in windows) if t is not None]
    ends = [t for t in (_time(w.get("end")) for w in windows) if t is not None]
    stations = alert.get("station_ids") or []
    return SystemAlertRow(
        alert_id=alert_id,
        type=_text(alert.get("type")),
        station_ids=frozenset(str(s) for s in stations if isinstance(s, str | int)),
        summary=_text(alert.get("summary")),
        description=_text(alert.get("description")),
        starts_at=min(starts) if starts else None,
        ends_at=max(ends) if ends else None,
        last_updated=_time(alert.get("last_updated")),
    )


def system_alert_rows(snapshot: Snapshot) -> list[SystemAlertRow]:
    """Convert a system_alerts snapshot into one row per alert.

    Args:
        snapshot: A system_alerts snapshot.

    Returns:
        The rows, skipping entries without an alert ID.
    """
    data = snapshot.payload.get("data")
    alerts = data.get("alerts") if isinstance(data, Mapping) else None
    if not isinstance(alerts, list):
        return []
    rows = (_row(a) for a in alerts if isinstance(a, Mapping))
    return [row for row in rows if row is not None]
