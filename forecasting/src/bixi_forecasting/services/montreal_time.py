"""Conversions between UTC hour starts and Montreal local time.

Hours are held as UTC epoch seconds. Montreal's offset is a whole number of
hours, so a UTC hour start is also a local hour start.
"""

from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("America/Montreal")
SECONDS_PER_HOUR = 3_600


def local_midnight(day: date) -> int:
    """Find the start of a local day.

    Args:
        day: The Montreal calendar date.

    Returns:
        The day's first hour in epoch seconds.
    """
    return int(datetime.combine(day, time.min, ZONE).timestamp())


def hour_floor(moment: datetime) -> int:
    """Round a moment down to the start of its hour.

    Args:
        moment: An aware moment, or a naive one read as Montreal local time.

    Returns:
        The hour start in epoch seconds.
    """
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ZONE)
    seconds = int(moment.timestamp())
    return seconds - seconds % SECONDS_PER_HOUR


def utc_hour(hour: int) -> datetime:
    """Convert an hour start to an aware UTC datetime.

    Args:
        hour: Hour start in epoch seconds.

    Returns:
        The same instant in UTC.
    """
    return datetime.fromtimestamp(hour, UTC)
