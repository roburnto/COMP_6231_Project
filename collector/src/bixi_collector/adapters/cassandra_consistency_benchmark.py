"""Throughput and latency of writes and reads at each consistency level."""

import time
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Any

from bixi_collector.adapters.cassandra_request_runner import CassandraRequestRunner
from bixi_collector.domain.benchmark_report import BenchmarkReport
from bixi_collector.domain.cassandra_request import CassandraRequest
from bixi_collector.domain.latency_summary import LatencySummary
from bixi_collector.domain.phase_result import PhaseResult
from bixi_collector.services.station_status_rows import MONTREAL

TABLE = "station_status_history"
# Synthetic stations never match a feed station, so the board and the model never read them.
STATION_PREFIX = "benchmark-"
# Spreading keys over many partitions makes every node act as a replica.
PARTITIONS = 64
LEVELS = ("ONE", "QUORUM", "ALL")

INSERT = (
    f"INSERT INTO {TABLE} (station_id, day, reported_at, bikes_available, docks_available)"
    " VALUES (?, ?, ?, ?, ?)"
)
SELECT = f"SELECT bikes_available FROM {TABLE} WHERE station_id = ? AND day = ? AND reported_at = ?"


class CassandraConsistencyBenchmark:
    """Writes synthetic history rows and reads them back at each consistency level."""

    def __init__(
        self,
        session: Any,
        runner: CassandraRequestRunner,
        deployment: str,
        concurrency: int,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Prepare the statements.

        Args:
            session: An open Cassandra session in the project keyspace.
            runner: Sends requests concurrently and logs each one.
            deployment: Where the cluster runs, one device or laptops.
            concurrency: Requests the runner allows in flight, for the report.
            clock: Monotonic clock in seconds, used for throughput.
        """
        self._runner = runner
        self._deployment = deployment
        self._concurrency = concurrency
        self._clock = clock
        self._insert = session.prepare(INSERT)
        self._insert.is_idempotent = True
        self._select = session.prepare(SELECT)
        self._select.is_idempotent = True

    def run(self, started_at: datetime, requests: int, warmup: int) -> BenchmarkReport:
        """Run untimed warm-up writes, then timed writes and reads at each level.

        Args:
            started_at: UTC start time, which also seeds the row keys.
            requests: Writes, and then reads, at each level.
            warmup: Untimed writes sent first.

        Returns:
            The report.
        """
        keys = [self._key(started_at, i) for i in range(warmup + requests * len(LEVELS))]
        self._runner.run([self._write(key, "QUORUM", "benchmark_warmup") for key in keys[:warmup]])

        writes: dict[str, PhaseResult] = {}
        reads: dict[str, PhaseResult] = {}
        for index, level in enumerate(LEVELS):
            offset = warmup + index * requests
            level_keys = keys[offset : offset + requests]
            writes[level] = self._phase(
                [self._write(k, level, "benchmark_write") for k in level_keys]
            )
            reads[level] = self._phase([self._read(k, level) for k in level_keys])
        return BenchmarkReport(
            started_at=started_at,
            deployment=self._deployment,
            concurrency=self._concurrency,
            table=TABLE,
            station_prefix=STATION_PREFIX,
            writes=writes,
            reads=reads,
        )

    def _phase(self, requests: Sequence[CassandraRequest]) -> PhaseResult:
        """Send one set of requests and summarize them.

        Args:
            requests: The requests, all of one operation and level.

        Returns:
            Their throughput and latency.
        """
        started = self._clock()
        records = self._runner.run(requests)
        elapsed = self._clock() - started
        return PhaseResult(
            requests=len(records),
            failed=sum(1 for record in records if not record.success),
            elapsed_seconds=elapsed,
            latency=LatencySummary.of([r.latency_ms for r in records if r.success]),
        )

    @staticmethod
    def _key(started_at: datetime, index: int) -> tuple[str, Any, datetime]:
        """Build a unique primary key for one benchmark row.

        Args:
            started_at: UTC start time of the run.
            index: Position of the row in the run.

        Returns:
            The station ID, day and reported_at of the row.
        """
        # Cassandra timestamps have millisecond precision, so rows are a millisecond apart.
        reported_at = started_at + timedelta(milliseconds=index)
        station_id = f"{STATION_PREFIX}{index % PARTITIONS}"
        return station_id, started_at.astimezone(MONTREAL).date(), reported_at

    def _write(
        self, key: tuple[str, Any, datetime], level: str, operation: str
    ) -> CassandraRequest:
        """Build a write of one benchmark row.

        Args:
            key: The row's primary key.
            level: Consistency level.
            operation: Name for the request log.

        Returns:
            The request.
        """
        return CassandraRequest(operation, self._insert, (*key, 0, 0), level)

    def _read(self, key: tuple[str, Any, datetime], level: str) -> CassandraRequest:
        """Build a read of one benchmark row.

        Args:
            key: The row's primary key.
            level: Consistency level.

        Returns:
            The request.
        """
        return CassandraRequest("benchmark_read", self._select, key, level)
