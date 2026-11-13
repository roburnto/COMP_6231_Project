"""Storing stations in Cassandra."""

from collections.abc import Mapping, Sequence

from cassandra.cluster import Session
from cassandra.concurrent import execute_concurrent_with_args
from cassandra.query import UNSET_VALUE, PreparedStatement

from bixi_pipeline.domain.station import Station


class CassandraStationWriter:
    """Writes to the stations table."""

    def __init__(self, session: Session, concurrency: int) -> None:
        """Prepare the statements.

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
        # An update sets only this column, so it never erases the feed's station details.
        self._update_arrondissement = session.prepare(
            "UPDATE stations SET arrondissement = ? WHERE station_id = ?"
        )
        self._update_arrondissement.is_idempotent = True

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
        self._execute(self._insert, params)

    def write_arrondissements(self, arrondissements: Mapping[str, str]) -> None:
        """Set the arrondissement of existing stations, leaving their other columns.

        Args:
            arrondissements: Arrondissement name per station ID.
        """
        params = [(name, station_id) for station_id, name in arrondissements.items()]
        self._execute(self._update_arrondissement, params)

    def _execute(self, statement: PreparedStatement, params: list[tuple]) -> None:
        """Run a prepared statement for many parameter sets.

        Args:
            statement: The prepared statement.
            params: One parameter tuple per row.
        """
        execute_concurrent_with_args(
            self._session,
            statement,
            params,
            concurrency=self._concurrency,
            raise_on_first_error=True,
        )
