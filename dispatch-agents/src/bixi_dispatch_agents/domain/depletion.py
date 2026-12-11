"""How soon a station runs out at the forecast rate."""

MAX_MINUTES = 60


def minutes_until_empty(level: int, net_per_hour: float) -> int | None:
    """Estimate minutes until a count of bikes or docks reaches zero.

    Args:
        level: Bikes or docks available now.
        net_per_hour: Forecast change in that count over the hour, negative when it falls.

    Returns:
        0 when already at zero, minutes at the forecast rate when that is within the hour, or
        None when the count is not forecast to reach zero within the hour.
    """
    if level <= 0:
        return 0
    if net_per_hour >= 0:
        return None
    minutes = round(level / -net_per_hour * 60)
    return minutes if minutes <= MAX_MINUTES else None
