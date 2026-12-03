"""Port for storing each agent's AI metrics where every board can read them."""

from datetime import date
from typing import Protocol

from bixi_dispatch_agents.domain.ai_stats import AiStats


class AiMetricsStore(Protocol):
    """Keeps one row per agent and Montreal day."""

    def write(self, stats: AiStats) -> str | None:
        """Store an agent's stats, replacing its earlier row for the day.

        Args:
            stats: The stats.

        Returns:
            The consistency level the row was written at, "QUORUM" or "ONE", or None if
            the write failed at both.
        """
        ...

    def read_day(self, day: date) -> list[AiStats] | None:
        """Read every agent's row for a day.

        Args:
            day: Montreal day.

        Returns:
            The rows, or None if the read failed.
        """
        ...
