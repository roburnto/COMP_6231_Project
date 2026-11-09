"""Retry delay calculation."""


def backoff_seconds(failures: int, base_seconds: int, max_seconds: int) -> int:
    """Calculate a capped exponential retry delay.

    Args:
        failures: Number of consecutive failures so far.
        base_seconds: Delay after the first failure.
        max_seconds: Longest allowed delay.

    Returns:
        The delay in seconds before the next attempt.
    """
    # The exponent is limited so the delay cannot grow into a huge integer.
    exponent = min(max(failures - 1, 0), 32)
    return min(base_seconds * 2**exponent, max_seconds)
