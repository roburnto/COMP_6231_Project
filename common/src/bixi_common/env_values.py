"""Parsing of settings from the environment, shared by every service."""

from collections.abc import Mapping
from datetime import UTC, datetime

DEPLOYMENTS = ("one-device", "laptops")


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


def contact_points(env: Mapping[str, str]) -> tuple[str, ...]:
    """Read the Cassandra contact points, ignoring blanks.

    Args:
        env: Environment variables to read from.

    Returns:
        The node names or addresses in CASSANDRA_CONTACT_POINTS, empty if it is not set.
    """
    points = (point.strip() for point in env.get("CASSANDRA_CONTACT_POINTS", "").split(","))
    return tuple(point for point in points if point)


def deployment(env: Mapping[str, str]) -> str:
    """Read where the cluster runs, for run reports.

    Args:
        env: Environment variables to read from.

    Returns:
        "one-device" unless BIXI_DEPLOYMENT says "laptops".

    Raises:
        ValueError: If BIXI_DEPLOYMENT is set to anything else.
    """
    value = env.get("BIXI_DEPLOYMENT", "one-device")
    if value not in DEPLOYMENTS:
        raise ValueError(f"BIXI_DEPLOYMENT must be one of {DEPLOYMENTS}, got {value!r}")
    return value
