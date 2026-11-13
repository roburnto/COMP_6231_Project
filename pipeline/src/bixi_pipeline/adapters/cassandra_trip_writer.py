"""Storing trip events in Cassandra."""

from collections.abc import Sequence
from datetime import date

from cassandra.cluster import Session
from cassandra.query import UNSET_VALUE

from bixi_pipeline.adapters.cassandra_partition_writer import CassandraPartitionWriter
from bixi_pipeline.domain.trip_event import TripEvent


class CassandraTripWriter:
    """Writes to the station_trips_by_day table."""

    def __init__(self, session: Session, concurrency: int) -> None:
        """Prepare the statement.

        Args:
            session: An open session.
            concurrency: Requests allowed in flight.
        """
        self._writer = CassandraPartitionWriter(session, concurrency)
        self._insert = session.prepare(
            "INSERT INTO station_trips_by_day "
            "(station_id, day, event_time, trip_id, direction, other_station_id, duration_sec) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)"
        )
        self._insert.is_idempotent = True

    def write(self, events: Sequence[TripEvent]) -> None:
        """Store events, replacing any with the same key.

        Args:
            events: The events to store.
        """
        # Unset values write nothing, whereas null values would create tombstones.
        params = [
            (
                e.station_id,
                e.day,
                e.event_time,
                e.trip_id,
                e.direction,
                UNSET_VALUE if e.other_station_id is None else e.other_station_id,
                UNSET_VALUE if e.duration_sec is None else e.duration_sec,
            )
            for e in events
        ]
        partitions: dict[tuple[str, date], list[tuple]] = {}
        for row in params:
            partitions.setdefault((row[0], row[1]), []).append(row)
        self._writer.write(self._insert, partitions.values())
