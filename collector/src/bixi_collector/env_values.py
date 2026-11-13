"""Parsing of optional values from the environment."""

from collections.abc import Mapping
from datetime import UTC, datetime


def positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    """Read a positive integer from the environment.

    Args:
        env: Environment variables to read from.
        name: Name of the variable.
        default: Value to use when the variable is not set.

    Returns:
        The parsed value.

    Raises:
        ValueError: If the value is not a positive integer.
    """
    raw = env.get(name) or str(default)
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from error
    if value <= 0:
        raise ValueError(f"{name} must be positive, got {value}")
    return value


def utc_time(env: Mapping[str, str], name: str) -> datetime | None:
    """Read an optional ISO 8601 time from the environment.

    Args:
        env: Environment variables to read from.
        name: Name of the variable.

    Returns:
        The time in UTC, assuming UTC when no offset is given, or None if unset.

    Raises:
        ValueError: If the value is not an ISO 8601 time.
    """
    raw = env.get(name)
    if not raw:
        return None
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
