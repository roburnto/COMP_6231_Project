"""Conversion of station_status snapshots into table rows."""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from bixi_collector.domain.snapshot import Snapshot
from bixi_collector.domain.station_status_row import StationStatusRow

MONTREAL = ZoneInfo("America/Montreal")

# BIXI sometimes reports times near the 1970 epoch, which cannot be real reports.
EARLIEST_PLAUSIBLE_REPORT = int(datetime(2000, 1, 1, tzinfo=UTC).timestamp())


def _integer(value: Any) -> int | None:
    """Return a value if it is a GBFS integer.

    Args:
        value: The raw JSON value.

    Returns:
        The integer, or None if it is missing or not an integer.
    """
    # bool is a subclass of int, but is not a valid GBFS integer.
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _flag(value: Any) -> bool | None:
    """Read a GBFS flag, which BIXI sends as 0 or 1 and the spec allows as a boolean.

    Args:
        value: The raw JSON value.

    Returns:
        The flag, or None if it is missing or not a flag.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return value == 1
    return None


def _report_time(value: Any) -> datetime | None:
    """Convert a last_reported value to a UTC time, if it is plausible.

    Args:
        value: The raw last_reported value, in Unix seconds.

    Returns:
        The time, or None if it is missing or implausibly old.
    """
    seconds = _integer(value)
    if seconds is None or seconds < EARLIEST_PLAUSIBLE_REPORT:
        return None
    return datetime.fromtimestamp(seconds, UTC)


def _row(station: Mapping[str, Any], fetched_at: datetime) -> StationStatusRow | None:
    """Convert one station entry into a row.

    Args:
        station: One element of the feed's stations list.
        fetched_at: UTC time the snapshot was fetched.

    Returns:
        The row, or None if the entry has no usable station ID.
    """
    station_id = station.get("station_id")
    if isinstance(station_id, int) and not isinstance(station_id, bool):
        station_id = str(station_id)
    if not isinstance(station_id, str) or not station_id:
        return None
    reported_at = _report_time(station.get("last_reported"))
    return StationStatusRow(
        station_id=station_id,
        reported_at=reported_at,
        day=reported_at.astimezone(MONTREAL).date() if reported_at else None,
        last_seen_at=fetched_at,
        bikes_available=_integer(station.get("num_bikes_available")),
        docks_available=_integer(station.get("num_docks_available")),
        is_installed=_flag(station.get("is_installed")),
        is_renting=_flag(station.get("is_renting")),
        is_returning=_flag(station.get("is_returning")),
    )


def station_status_rows(snapshot: Snapshot) -> list[StationStatusRow]:
    """Convert a station_status snapshot into one row per station.

    Args:
        snapshot: A station_status snapshot.

    Returns:
        The rows, skipping entries without a station ID.
    """
    data = snapshot.payload.get("data")
    stations = data.get("stations") if isinstance(data, Mapping) else None
    if not isinstance(stations, list):
        return []
    rows = (_row(s, snapshot.fetched_at) for s in stations if isinstance(s, Mapping))
    return [row for row in rows if row is not None]
