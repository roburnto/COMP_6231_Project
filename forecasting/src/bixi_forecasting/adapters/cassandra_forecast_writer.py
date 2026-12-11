"""Storing forecasts in Cassandra."""

import logging
import time
from collections.abc import Callable, Sequence

from cassandra import OperationTimedOut, Unavailable, WriteTimeout
from cassandra.cluster import NoHostAvailable, Session
from cassandra.concurrent import execute_concurrent_with_args
from cassandra.protocol import OverloadedErrorMessage

from bixi_forecasting.domain.forecast_row import ForecastRow

logger = logging.getLogger(__name__)

# Errors a busy or briefly short cluster gives, worth sending the same rows again for.
RETRYABLE = (OperationTimedOut, WriteTimeout, Unavailable, NoHostAvailable, OverloadedErrorMessage)


class CassandraForecastWriter:
    """Writes station_demand_forecast, keyed by station and hour so reruns overwrite.

    Rows go in batches, so only one batch of requests is in memory at a time, and a batch's
    failed rows are sent again after a pause that doubles each time.
    """

    def __init__(
        self,
        session: Session,
        concurrency: int,
        batch_rows: int = 2_000,
        retries: int = 5,
        backoff_seconds: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Prepare the statement.

        Args:
            session: An open session.
            concurrency: Requests allowed in flight.
            batch_rows: Rows sent before waiting for all of them to finish.
            retries: Times a batch's failed rows are sent again before giving up.
            backoff_seconds: Pause before the first retry, doubled for each later one.
            sleep: Waits between retries, replaced in tests.
        """
        self._session = session
        self._concurrency = concurrency
        self._batch_rows = batch_rows
        self._retries = retries
        self._backoff_seconds = backoff_seconds
        self._sleep = sleep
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

        Raises:
            Exception: The last error of a row that still failed after every retry, or the
                first error that is not worth retrying.
        """
        for first in range(0, len(rows), self._batch_rows):
            self._write_batch(
                [
                    (r.station_id, r.forecast_hour, r.predicted_departures, r.predicted_arrivals)
                    for r in rows[first : first + self._batch_rows]
                ]
            )
            logger.info(
                "Wrote %d of %d forecast rows", min(first + self._batch_rows, len(rows)), len(rows)
            )
        return len(rows)

    def _write_batch(self, params: list[tuple]) -> None:
        """Send one batch, retrying the rows that failed.

        Args:
            params: Statement values, one tuple per row.

        Raises:
            Exception: As for write, or RuntimeError if the driver keeps giving a wrong number
                of results.
        """
        pending = params
        for attempt in range(self._retries + 1):
            results = execute_concurrent_with_args(
                self._session,
                self._insert,
                pending,
                concurrency=self._concurrency,
                raise_on_first_error=False,
            )
            if len(results) != len(pending):
                # The inserts are idempotent, so a result count the driver should never give is
                # answered by sending the whole batch again, not by crashing a long run.
                logger.warning(
                    "The driver gave %d results for %d forecast rows, sending the batch again",
                    len(results),
                    len(pending),
                )
                if attempt == self._retries:
                    raise RuntimeError(
                        f"The driver gave {len(results)} results for {len(pending)} rows "
                        f"after {self._retries + 1} tries"
                    )
                self._sleep(self._backoff_seconds * 2**attempt)
                continue
            failed = [
                (p, result) for p, (ok, result) in zip(pending, results, strict=True) if not ok
            ]
            if not failed:
                return
            fatal = [e for _, e in failed if not isinstance(e, RETRYABLE)]
            if fatal:
                raise fatal[0]
            error = failed[-1][1]
            if attempt == self._retries:
                raise error
            pause = self._backoff_seconds * 2**attempt
            logger.warning(
                "%d of %d forecast rows failed (%s), retrying in %.0f s",
                len(failed),
                len(pending),
                type(error).__name__,
                pause,
            )
            self._sleep(pause)
            pending = [p for p, _ in failed]
