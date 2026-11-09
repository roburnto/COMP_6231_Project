"""Storing trip events in Cassandra."""

from collections.abc import Sequence

from cassandra.cluster import Session
from cassandra.concurrent import execute_concurrent_with_args
from cassandra.query import UNSET_VALUE

from bixi_pipeline.domain.trip_event import TripEvent


class CassandraTripWriter:
    """Writes to the station_trips_by_day table."""

    def __init__(self, session: Session, concurrency: int) -> None:
        """Prepare the statement.

        Args:
            session: An open session.
            concurrency: Requests allowed in flight.
        """
        self._session = session
        self._concurrency = concurrency
        self._insert = session.prepare(
            "INSERT INTO station_trips_by_day "
            "(station_id, day, event_time, trip_id, direction, other_station_id, duration_sec) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)"
        )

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
        execute_concurrent_with_args(
            self._session,
            self._insert,
            params,
            concurrency=self._concurrency,
            raise_on_first_error=True,
        )
