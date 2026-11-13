"""Interface for storing per-station aggregates."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from bixi_pipeline.domain.demand_row import DemandRow
from bixi_pipeline.domain.flow_row import FlowRow


class AggregateWriter(Protocol):
    """Stores hourly counts, average demand and average flows."""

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

    def write_flows(self, origin_station_id: str, rows: Sequence[FlowRow]) -> None:
        """Store an origin station's average trips to each destination.

        Args:
            origin_station_id: The origin station.
            rows: One row per weekday, hour and destination with trips.
        """
        ...
