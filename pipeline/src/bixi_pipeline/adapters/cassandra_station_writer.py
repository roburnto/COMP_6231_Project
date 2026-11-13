"""Storing stations in Cassandra."""

from collections.abc import Sequence

from cassandra.cluster import Session
from cassandra.concurrent import execute_concurrent_with_args
from cassandra.query import UNSET_VALUE

from bixi_pipeline.domain.station import Station


class CassandraStationWriter:
    """Writes to the stations table."""

    def __init__(self, session: Session, concurrency: int) -> None:
        """Prepare the statement.

        Args:
            session: An open session.
            concurrency: Requests allowed in flight.
        """
        self._session = session
        self._concurrency = concurrency
        self._insert = session.prepare(
            "INSERT INTO stations (station_id, name, latitude, longitude, capacity) "
            "VALUES (?, ?, ?, ?, ?)"
        )
        self._insert.is_idempotent = True

    def write(self, stations: Sequence[Station]) -> None:
        """Store stations, replacing any with the same ID.

        Args:
            stations: The stations to store.
        """
        params = [
            (
                s.station_id,
                s.name,
                s.latitude,
                s.longitude,
                UNSET_VALUE if s.capacity is None else s.capacity,
            )
            for s in stations
        ]
        execute_concurrent_with_args(
            self._session,
            self._insert,
            params,
            concurrency=self._concurrency,
            raise_on_first_error=True,
        )
