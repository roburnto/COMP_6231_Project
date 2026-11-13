"""Concurrent execution of Cassandra requests with per-request timing."""

import logging
import threading
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from bixi_collector.domain.cassandra_request import CassandraRequest
from bixi_collector.domain.request_record import RequestRecord
from bixi_collector.ports.request_log import RequestLog

logger = logging.getLogger(__name__)


class CassandraRequestRunner:
    """Sends requests asynchronously with a bounded number in flight, and logs each one.

    Attributes:
        requests: Requests sent so far.
        failures: Requests that have failed so far.
    """

    def __init__(
        self,
        session: Any,
        request_log: RequestLog,
        concurrency: int,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Initialize the runner.

        Args:
            session: An open Cassandra session, with one execution profile per consistency level.
            request_log: Receives one entry per request.
            concurrency: Requests allowed in flight.
            clock: Monotonic clock in seconds, used to measure latency.
        """
        self._session = session
        self._log = request_log
        self._concurrency = concurrency
        self._clock = clock
        self.requests = 0
        self.failures = 0

    def run(self, requests: Sequence[CassandraRequest]) -> list[RequestRecord]:
        """Send requests and wait until every one has finished.

        Args:
            requests: The requests to send.

        Returns:
            Exactly one record per request, in the same order.
        """
        records: list[RequestRecord | None] = [None] * len(requests)
        slots = threading.Semaphore(self._concurrency)
        for index, request in enumerate(requests):
            slots.acquire()
            finish = self._finisher(records, index, request, slots)
            try:
                future = self._session.execute_async(
                    request.statement,
                    request.parameters,
                    execution_profile=request.consistency,
                )
            # A request that cannot be sent is a failed request, not a crash.
            except Exception as error:
                finish(error)
                continue
            future.add_callbacks(
                callback=lambda _result, done=finish: done(None),
                errback=lambda error, done=finish: done(error),
            )
        # Holding every slot means no request is still in flight.
        for _ in range(self._concurrency):
            slots.acquire()
        for _ in range(self._concurrency):
            slots.release()

        # A request whose outcome was never recorded counts as failed.
        finished = [
            record
            if record is not None
            else RequestRecord(
                datetime.now(UTC), request.operation, request.consistency, False, 0.0, "NoResult"
            )
            for record, request in zip(records, requests, strict=True)
        ]
        self.requests += len(finished)
        self.failures += sum(1 for record in finished if not record.success)
        return finished

    def _finisher(
        self,
        records: list[RequestRecord | None],
        index: int,
        request: CassandraRequest,
        slots: threading.Semaphore,
    ) -> Callable[[BaseException | None], None]:
        """Build the function that records a request's outcome and frees its slot.

        Args:
            records: Outcomes of the current run, filled in by position.
            index: Position of this request.
            request: The request being sent.
            slots: Semaphore limiting requests in flight.

        Returns:
            A function taking the request's error, or None on success.
        """
        sent_at = datetime.now(UTC)
        started = self._clock()

        def finish(error: BaseException | None) -> None:
            """Record the outcome of one request.

            Args:
                error: The error the request failed with, or None on success.
            """
            try:
                record = RequestRecord(
                    time=sent_at,
                    operation=request.operation,
                    consistency=request.consistency,
                    success=error is None,
                    latency_ms=(self._clock() - started) * 1000,
                    error=None if error is None else type(error).__name__,
                )
                records[index] = record
                self._log.record(record)
            # This runs on driver threads, so a logging or timing fault is logged, never raised.
            except Exception:
                logger.exception("Could not record the outcome of a %s request", request.operation)
            finally:
                slots.release()

        return finish
