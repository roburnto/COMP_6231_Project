"""Rows stored by one reduce task."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ReduceCounts:
    """What one reduce task wrote.

    Attributes:
        hourly_rows: Rows written to station_hourly_counts.
        demand_rows: Rows written to station_hourly_demand.
        flow_rows: Rows written to station_pair_flows.
        arrondissement_stations: Stations given an arrondissement.
    """

    hourly_rows: int
    demand_rows: int
    flow_rows: int
    arrondissement_stations: int
