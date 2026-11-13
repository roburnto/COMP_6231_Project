"""Interface for reading past station demand."""

from collections.abc import Sequence
from typing import Protocol


class HistorySource(Protocol):
    """Provides stations, their hourly counts and their stored averages."""

    def station_ids(self) -> list[str]:
        """List every station that has hourly counts.

        Returns:
            The station IDs.
        """
        ...

    def hourly_counts(
        self, station_ids: Sequence[str], start: int, end: int
    ) -> dict[str, dict[int, tuple[int, int]]]:
        """Read hourly departures and arrivals.

        Args:
            station_ids: Stations to read.
            start: First hour included, in epoch seconds.
            end: First hour excluded, in epoch seconds.

        Returns:
            Each station's counts keyed by hour start. Hours with no trips are absent.
        """
        ...

    def stored_demand(
        self, station_ids: Sequence[str]
    ) -> dict[str, list[tuple[int, int, float, float]]]:
        """Read average demand by weekday and hour.

        Args:
            station_ids: Stations to read.

        Returns:
            Each station's weekday, hour, average departures and average arrivals.
        """
        ...
