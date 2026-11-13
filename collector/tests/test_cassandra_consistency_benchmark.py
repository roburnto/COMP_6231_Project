"""Tests for CassandraConsistencyBenchmark."""

import itertools
from collections import Counter
from datetime import UTC, datetime
from unittest.mock import Mock

from bixi_collector.adapters.cassandra_consistency_benchmark import (
    STATION_PREFIX,
    CassandraConsistencyBenchmark,
)
from bixi_collector.adapters.cassandra_request_runner import CassandraRequestRunner
from fake_session import FakeSession

STARTED_AT = datetime(2026, 11, 13, 17, tzinfo=UTC)


def _run(session: FakeSession, requests: int = 10, warmup: int = 4) -> dict:
    """Run a benchmark over a fake session and return its report."""
    runner = CassandraRequestRunner(session, Mock(), concurrency=4)
    benchmark = CassandraConsistencyBenchmark(session, runner, "one-device", 4)
    return benchmark.run(STARTED_AT, requests, warmup).to_dict()


def test_sends_writes_and_reads_at_each_level() -> None:
    """Each level gets the requested writes and reads, after QUORUM warm-up writes."""
    session = FakeSession()

    report = _run(session)

    sent = Counter((cql.split()[0], level) for cql, _, level in session.executed)
    assert sent == {
        ("INSERT", "QUORUM"): 14,
        ("INSERT", "ONE"): 10,
        ("INSERT", "ALL"): 10,
        ("SELECT", "ONE"): 10,
        ("SELECT", "QUORUM"): 10,
        ("SELECT", "ALL"): 10,
    }
    assert list(report["levels"]) == ["ONE", "QUORUM", "ALL"]
    assert report["deployment"] == "one-device"


def test_rows_have_unique_keys_on_synthetic_stations() -> None:
    """Every write lands on its own row of a benchmark-only station."""
    session = FakeSession()

    _run(session)

    rows = session.tables["station_status_history"]
    assert len(rows) == 34
    assert all(key[0].startswith(STATION_PREFIX) for key in rows)


def test_reads_target_rows_written_at_the_same_level() -> None:
    """Each read asks for a key written earlier in the same level's phase."""
    session = FakeSession()

    _run(session)

    written = {(v[:3], lvl) for cql, v, lvl in session.executed if cql.startswith("INSERT")}
    reads = [(v, lvl) for cql, v, lvl in session.executed if cql.startswith("SELECT")]
    assert all(read in written for read in reads)


def test_failed_requests_are_reported_per_level() -> None:
    """Failures at ALL are counted and left out of the latency figures."""
    session = FakeSession(fail=lambda _cql, _params, level: level == "ALL")

    levels = _run(session)["levels"]

    assert levels["ALL"]["write"]["failed"] == 10
    assert levels["ALL"]["write"]["latency_ms"]["count"] == 0
    assert levels["ALL"]["write"]["throughput_per_second"] == 0.0
    assert levels["QUORUM"]["read"]["failed"] == 0


def test_throughput_uses_the_phase_duration() -> None:
    """Throughput is successful requests divided by the phase's wall-clock time."""
    session = FakeSession()
    runner = CassandraRequestRunner(session, Mock(), concurrency=4)
    # Each phase reads the benchmark clock twice, and the runner's own clock is separate.
    ticks = itertools.count(step=0.5)
    benchmark = CassandraConsistencyBenchmark(
        session, runner, "laptops", 4, clock=lambda: next(ticks)
    )

    report = benchmark.run(STARTED_AT, requests=10, warmup=1).to_dict()

    assert report["levels"]["ONE"]["write"]["throughput_per_second"] == 20.0
    assert report["deployment"] == "laptops"


def test_benchmark_rows_expire_after_a_day() -> None:
    """Every benchmark insert carries a one-day TTL, so runs leave no rows behind."""
    session = FakeSession()

    _run(session)

    inserts = {cql for cql, _, _ in session.executed if cql.startswith("INSERT")}
    assert inserts and all(cql.endswith("USING TTL 86400") for cql in inserts)
