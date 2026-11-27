"""Cassandra requests that are each written to a request log."""

import logging
import threading
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from bixi_common.domain.request_record import RequestRecord
from bixi_common.ports.request_log import RequestLog

logger = logging.getLogger(__name__)


class LoggedReader:
    """Sends requests at a named consistency level and logs each one, failed or not."""

    def __init__(
        self,
        session: Any,
        request_log: RequestLog,
        concurrency: int,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Initialize the reader.

        Args:
            session: An open session, with one execution profile per consistency level.
            request_log: Receives one entry per request.
            concurrency: Requests allowed in flight by run_each.
            clock: Monotonic clock in seconds, used to measure latency.
        """
        self._session = session
        self._log = request_log
        self._concurrency = concurrency
        self._clock = clock

    def run(
        self,
        statement: Any,
        values: Sequence[Any] | None,
        operation: str,
        consistency: str,
    ) -> list[Any] | None:
        """Send one request and wait for it.

        Args:
            statement: The prepared statement.
            values: Bound values, or None for a statement without any.
            operation: Short name for the request log.
            consistency: Name of the execution profile, such as "QUORUM" or "ONE".

        Returns:
            Every row of the result, or None if the request failed.
        """
        sent_at = datetime.now(UTC)
        started = self._clock()
        error: BaseException | None = None
        rows: list[Any] = []
        try:
            if values is None:
                result = self._session.execute(statement, execution_profile=consistency)
            else:
                result = self._session.execute(statement, values, execution_profile=consistency)
            rows = list(result or [])
        # Any driver error, such as Unavailable or NoHostAvailable, is a failed request.
        except Exception as caught:
            error = caught
        self.record(sent_at, started, operation, consistency, error)
        if error is not None:
            logger.warning("%s at %s failed: %s", operation, consistency, type(error).__name__)
            return None
        return rows

    def run_each(
        self,
        statement: Any,
        parameters: Sequence[tuple[Any, ...]],
        operation: str,
        consistency: str,
    ) -> list[list[Any] | None]:
        """Send one request per parameter set, with a bounded number in flight.

        Args:
            statement: The prepared statement.
            parameters: Values for each request.
            operation: Short name for the request log.
            consistency: Name of the execution profile.

        Returns:
            Each request's rows in the same order, or None where the request failed.
        """
        results: list[list[Any] | None] = [None] * len(parameters)
        slots = threading.Semaphore(self._concurrency)
        for index, values in enumerate(parameters):
            slots.acquire()
            finish = self._finisher(results, index, operation, consistency, slots)
            try:
                future = self._session.execute_async(
                    statement, values, execution_profile=consistency
                )
            # A request that cannot be sent is a failed request, not a crash.
            except Exception as error:
                finish(None, error)
                continue
            future.add_callbacks(
                callback=lambda rows, done=finish: done(rows, None),
                errback=lambda error, done=finish: done(None, error),
            )
        # Holding every slot means no request is still in flight.
        for _ in range(self._concurrency):
            slots.acquire()
        for _ in range(self._concurrency):
            slots.release()
        return results

    def record(
        self,
        sent_at: datetime,
        started: float,
        operation: str,
        consistency: str,
        error: BaseException | None,
    ) -> None:
        """Append one request to the request log.

        Args:
            sent_at: UTC time the request was sent.
            started: Clock reading when the request was sent.
            operation: Short name of the request.
            consistency: Level the request used.
            error: The error the request failed with, or None on success.
        """
        self._log.record(
            RequestRecord(
                time=sent_at,
                operation=operation,
                consistency=consistency,
                success=error is None,
                latency_ms=(self._clock() - started) * 1000,
                error=None if error is None else type(error).__name__,
            )
        )

    def _finisher(
        self,
        results: list[list[Any] | None],
        index: int,
        operation: str,
        consistency: str,
        slots: threading.Semaphore,
    ) -> Callable[[Any, BaseException | None], None]:
        """Build the function that stores a request's rows, logs it and frees its slot.

        Args:
            results: Rows of the current batch, filled in by position.
            index: Position of this request.
            operation: Short name for the request log.
            consistency: Name of the execution profile.
            slots: Semaphore limiting requests in flight.

        Returns:
            A function taking the request's rows and its error, or None on success.
        """
        sent_at = datetime.now(UTC)
        started = self._clock()

        def finish(rows: Any, error: BaseException | None) -> None:
            """Record the outcome of one request.

            Args:
                rows: The first page of rows, if the request succeeded.
                error: The error the request failed with, or None on success.
            """
            try:
                if error is None:
                    results[index] = list(rows or [])
                self.record(sent_at, started, operation, consistency, error)
            # This runs on driver threads, so a logging fault is logged, never raised.
            except Exception:
                logger.exception("Could not record the outcome of a %s request", operation)
            finally:
                slots.release()

        return finish
