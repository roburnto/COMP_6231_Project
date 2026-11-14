"""Runtime settings for replaying recorded snapshots."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from bixi_collector.env_values import utc_time


@dataclass(frozen=True)
class ReplaySettings:
    """Which recorded snapshots to replay, and how fast.

    Attributes:
        speed: Speed factor relative to the recording, where 0 means as fast as possible.
        start: If set, skip snapshots fetched before this UTC time.
        end: If set, skip snapshots fetched at or after this UTC time.
    """

    speed: float
    start: datetime | None
    end: datetime | None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "ReplaySettings":
        """Build settings from environment variables, applying defaults.

        Args:
            env: Environment variables to read from.

        Returns:
            The loaded settings.

        Raises:
            ValueError: If a value is invalid.
        """
        speed = float(env.get("REPLAY_SPEED") or "0")
        if speed < 0:
            raise ValueError(f"REPLAY_SPEED must not be negative, got {speed}")
        start = utc_time(env, "REPLAY_START")
        end = utc_time(env, "REPLAY_END")
        if start is not None and end is not None and end <= start:
            raise ValueError("REPLAY_END must be after REPLAY_START")
        return cls(speed=speed, start=start, end=end)
