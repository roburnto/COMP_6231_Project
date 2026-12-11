"""Reading hourly counts and average demand from Cassandra."""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from cassandra.cluster import Session
from cassandra.concurrent import execute_concurrent_with_args

from bixi_forecasting.services.montreal_time import utc_hour

logger = logging.getLogger(__name__)

# Times a read is sent again if the driver gives a wrong number of results.
READ_TRIES = 3


def _epoch(moment: datetime) -> int:
    """Convert a timestamp returned by the driver to epoch seconds.

    Args:
        moment: A naive UTC datetime, as the driver returns timestamps.

    Returns:
        The epoch seconds.
    """
    return int(moment.replace(tzinfo=UTC).timestamp())


class CassandraHistoryReader:
    """Reads station_hourly_counts and station_hourly_demand one partition per station."""

    def __init__(self, session: Session, concurrency: int) -> None:
        """Prepare the statements.

        Args:
            session: An open session.
            concurrency: Requests allowed in flight.
        """
        self._session = session
        self._concurrency = concurrency
        self._select_counts = session.prepare(
            "SELECT hour_start, departures, arrivals FROM station_hourly_counts "
            "WHERE station_id = ? AND hour_start >= ? AND hour_start < ?"
        )
        self._select_demand = session.prepare(
            "SELECT weekday, hour, avg_departures, avg_arrivals FROM station_hourly_demand "
            "WHERE station_id = ?"
        )

    def _concurrent(self, statement: Any, params: Sequence[tuple]) -> list[Any]:
        """Run one read per parameter set, sending them again if the results do not match.

        Reads change nothing, so a wrong number of results from the driver is answered by
        reading again, and not by stopping a training run.

        Args:
            statement: The prepared statement.
            params: Statement values, one tuple per read.

        Returns:
            One (success, rows or error) pair per parameter set, in order.

        Raises:
            RuntimeError: If every try gave a wrong number of results.
        """
        for attempt in range(READ_TRIES):
            results = execute_concurrent_with_args(
                self._session, statement, params, concurrency=self._concurrency
            )
            if len(results) == len(params):
                return results
            logger.warning(
                "The driver gave %d results for %d reads (try %d of %d)",
                len(results),
                len(params),
                attempt + 1,
                READ_TRIES,
            )
        raise RuntimeError(f"The driver gave {len(results)} results for {len(params)} reads")

    def station_ids(self) -> list[str]:
        """List every station that has hourly counts.

        Returns:
            The station IDs, sorted.
        """
        rows = self._session.execute("SELECT DISTINCT station_id FROM station_hourly_counts")
        return sorted(row.station_id for row in rows)

    def hourly_counts(
        self, station_ids: Sequence[str], start: int, end: int
    ) -> dict[str, dict[int, tuple[int, int]]]:
        """Read hourly departures and arrivals, one concurrent query per station.

        Args:
            station_ids: Stations to read.
            start: First hour included, in epoch seconds.
            end: First hour excluded, in epoch seconds.

        Returns:
            Each station's counts keyed by hour start. Hours with no trips are absent.
        """
        params = [(station_id, utc_hour(start), utc_hour(end)) for station_id in station_ids]
        results = self._concurrent(self._select_counts, params)
        counts: dict[str, dict[int, tuple[int, int]]] = {}
        for station_id, (success, rows) in zip(station_ids, results, strict=True):
            if not success:
                raise rows
            # Iterating a result set fetches its remaining pages.
            counts[station_id] = {
                _epoch(row.hour_start): (row.departures or 0, row.arrivals or 0) for row in rows
            }
        return counts

    def stored_demand(
        self, station_ids: Sequence[str]
    ) -> dict[str, list[tuple[int, int, float, float]]]:
        """Read average demand by weekday and hour.

        Args:
            station_ids: Stations to read.

        Returns:
            Each station's weekday, hour, average departures and average arrivals.
        """
        results = self._concurrent(
            self._select_demand, [(station_id,) for station_id in station_ids]
        )
        demand: dict[str, list[tuple[int, int, float, float]]] = {}
        for station_id, (success, rows) in zip(station_ids, results, strict=True):
            if not success:
                raise rows
            demand[station_id] = [
                (row.weekday, row.hour, row.avg_departures or 0.0, row.avg_arrivals or 0.0)
                for row in rows
            ]
        return demand
