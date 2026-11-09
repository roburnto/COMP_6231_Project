"""Timing rules for polling a feed."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PollTiming:
    """Delays applied between polls of a feed.

    Attributes:
        min_poll_seconds: Shortest allowed delay between successful polls.
        backoff_base_seconds: Retry delay after the first failure.
        backoff_max_seconds: Longest allowed retry delay.
    """

    min_poll_seconds: int
    backoff_base_seconds: int
    backoff_max_seconds: int
