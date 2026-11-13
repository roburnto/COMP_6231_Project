"""Storing forecasts in Cassandra."""

from collections.abc import Sequence

from cassandra.cluster import Session
from cassandra.concurrent import execute_concurrent_with_args

from bixi_forecasting.domain.forecast_row import ForecastRow


class CassandraForecastWriter:
    """Writes station_demand_forecast, keyed by station and hour so reruns overwrite."""

    def __init__(self, session: Session, concurrency: int) -> None:
        """Prepare the statement.

        Args:
            session: An open session.
            concurrency: Requests allowed in flight.
        """
        self._session = session
        self._concurrency = concurrency
        self._insert = session.prepare(
            "INSERT INTO station_demand_forecast "
            "(station_id, forecast_hour, predicted_departures, predicted_arrivals) "
            "VALUES (?, ?, ?, ?)"
        )
        self._insert.is_idempotent = True

    def write(self, rows: Sequence[ForecastRow]) -> int:
        """Store forecast rows.

        Args:
            rows: The rows to store.

        Returns:
            The number of rows written.
        """
        params = [
            (r.station_id, r.forecast_hour, r.predicted_departures, r.predicted_arrivals)
            for r in rows
        ]
        execute_concurrent_with_args(
            self._session,
            self._insert,
            params,
            concurrency=self._concurrency,
            raise_on_first_error=True,
        )
        return len(params)
