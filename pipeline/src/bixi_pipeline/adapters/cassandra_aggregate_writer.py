"""Storing per-station aggregates in Cassandra."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

from cassandra.cluster import Session
from cassandra.query import PreparedStatement

from bixi_pipeline.adapters.cassandra_partition_writer import CassandraPartitionWriter
from bixi_pipeline.domain.demand_row import DemandRow
from bixi_pipeline.domain.flow_row import FlowRow


class CassandraAggregateWriter:
    """Writes to the station_hourly_counts, station_hourly_demand and station_pair_flows tables."""

    def __init__(self, session: Session, concurrency: int) -> None:
        """Prepare the statements.

        Args:
            session: An open session.
            concurrency: Requests allowed in flight.
        """
        self._writer = CassandraPartitionWriter(session, concurrency)
        self._insert_count = session.prepare(
            "INSERT INTO station_hourly_counts (station_id, hour_start, departures, arrivals) "
            "VALUES (?, ?, ?, ?)"
        )
        self._insert_demand = session.prepare(
            "INSERT INTO station_hourly_demand "
            "(station_id, weekday, hour, avg_departures, avg_arrivals) VALUES (?, ?, ?, ?, ?)"
        )
        self._insert_flow = session.prepare(
            "INSERT INTO station_pair_flows "
            "(origin_station_id, weekday, hour, destination_station_id, avg_trips) "
            "VALUES (?, ?, ?, ?, ?)"
        )
        self._insert_count.is_idempotent = True
        self._insert_demand.is_idempotent = True
        self._insert_flow.is_idempotent = True

    def write_hourly_counts(self, station_id: str, counts: Mapping[int, list[int]]) -> None:
        """Store a station's final hourly counts.

        Args:
            station_id: The station.
            counts: Departures and arrivals, keyed by hour start in epoch seconds.
        """
        params = [
            (station_id, datetime.fromtimestamp(hour, UTC), departures, arrivals)
            for hour, (departures, arrivals) in counts.items()
        ]
        self._execute(self._insert_count, params)

    def write_demand(self, station_id: str, rows: Sequence[DemandRow]) -> None:
        """Store a station's average demand.

        Args:
            station_id: The station.
            rows: One row per weekday and hour.
        """
        params = [(station_id, r.weekday, r.hour, r.avg_departures, r.avg_arrivals) for r in rows]
        self._execute(self._insert_demand, params)

    def write_flows(self, origin_station_id: str, rows: Sequence[FlowRow]) -> None:
        """Store an origin station's average trips to each destination.

        Args:
            origin_station_id: The origin station.
            rows: One row per weekday, hour and destination with trips.
        """
        params = [
            (origin_station_id, r.weekday, r.hour, r.destination_station_id, r.avg_trips)
            for r in rows
        ]
        self._execute(self._insert_flow, params)

    def _execute(self, statement: PreparedStatement, params: list[tuple]) -> None:
        """Run a prepared statement for many parameter sets.

        Args:
            statement: The prepared statement.
            params: One parameter tuple per row.
        """
        self._writer.write(statement, [params])
