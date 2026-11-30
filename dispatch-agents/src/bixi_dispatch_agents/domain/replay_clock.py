"""Simulated time shared by a replayed policy and its tender table."""

from datetime import datetime


class ReplayClock:
    """Holds the replay's current time, set by the policy and read like a clock.

    Attributes:
        now: The current simulated UTC time.
    """

    def __init__(self, start: datetime) -> None:
        """Start the clock.

        Args:
            start: UTC time the replay starts at.
        """
        self.now = start

    def __call__(self) -> datetime:
        """Read the clock.

        Returns:
            The current simulated time.
        """
        return self.now
