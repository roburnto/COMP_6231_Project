"""Interface for storing per-station aggregates."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from bixi_pipeline.domain.demand_row import DemandRow


class AggregateWriter(Protocol):
    """Stores hourly counts and average demand."""

    def write_hourly_counts(self, station_id: str, counts: Mapping[int, list[int]]) -> None:
        """Store a station's final hourly counts.

        Args:
            station_id: The station.
            counts: Departures and arrivals, keyed by hour start in epoch seconds.
        """
        ...

    def write_demand(self, station_id: str, rows: Sequence[DemandRow]) -> None:
        """Store a station's average demand.

        Args:
            station_id: The station.
            rows: One row per weekday and hour.
        """
        ...
