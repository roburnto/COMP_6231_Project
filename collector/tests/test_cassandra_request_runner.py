"""Tests for CassandraRequestRunner."""

import itertools
import threading
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

from bixi_collector.adapters.cassandra_request_runner import CassandraRequestRunner
from bixi_collector.domain.cassandra_request import CassandraRequest
from fake_session import FakeSession

STATEMENT = SimpleNamespace(cql="SELECT now() FROM system.local", is_idempotent=True)


def _requests(count: int, consistency: str = "QUORUM") -> list[CassandraRequest]:
    """Build numbered requests."""
    return [CassandraRequest("op", STATEMENT, (i,), consistency) for i in range(count)]


def test_records_every_request_in_order_and_logs_it() -> None:
    """Each request produces one log entry with its operation and level."""
    log = Mock()
    session = FakeSession()

    records = CassandraRequestRunner(session, log, concurrency=2).run(_requests(3, "ONE"))

    assert [e[1] for e in session.executed] == [(0,), (1,), (2,)]
    assert [e[2] for e in session.executed] == ["ONE", "ONE", "ONE"]
    assert all(r.success and r.consistency == "ONE" for r in records)
    assert log.record.call_count == 3


def test_latency_comes_from_the_clock() -> None:
    """Latency is the clock difference between sending and finishing, in milliseconds."""
    ticks = itertools.count(step=0.002)
    runner = CassandraRequestRunner(FakeSession(), Mock(), 1, clock=lambda: next(ticks))

    [record] = runner.run(_requests(1))

    assert abs(record.latency_ms - 2.0) < 1e-9


def test_failures_are_recorded_and_counted() -> None:
    """Failed requests are logged with their error type and counted on the runner."""
    session = FakeSession(fail=lambda _cql, params, _level: params[0] == 1)
    runner = CassandraRequestRunner(session, Mock(), concurrency=2)

    records = runner.run(_requests(3))

    assert [r.success for r in records] == [True, False, True]
    assert records[1].error == "TimeoutError"
    assert (runner.requests, runner.failures) == (3, 1)


def test_a_request_that_cannot_be_sent_is_a_failure() -> None:
    """An error raised while sending does not stop the remaining requests."""
    session = Mock()
    session.execute_async.side_effect = RuntimeError("no hosts")

    records = CassandraRequestRunner(session, Mock(), concurrency=1).run(_requests(2))

    assert [r.error for r in records] == ["RuntimeError", "RuntimeError"]


def test_never_exceeds_the_concurrency_limit() -> None:
    """Requests finishing on other threads never leave more than the limit in flight."""
    lock = threading.Lock()
    state = {"in_flight": 0, "peak": 0}

    def execute_async(*_: Any, **__: Any) -> SimpleNamespace:
        """Start a request that finishes shortly afterwards on a timer thread."""
        with lock:
            state["in_flight"] += 1
            state["peak"] = max(state["peak"], state["in_flight"])

        def add_callbacks(callback: Callable[[Any], None], errback: Callable[[Any], None]) -> None:
            """Finish the request on a timer thread."""

            def done() -> None:
                """Mark the request finished."""
                with lock:
                    state["in_flight"] -= 1
                callback([])

            threading.Timer(0.002, done).start()

        return SimpleNamespace(add_callbacks=add_callbacks)

    session = Mock()
    session.execute_async.side_effect = execute_async

    records = CassandraRequestRunner(session, Mock(), concurrency=3).run(_requests(30))

    assert len(records) == 30
    assert state["peak"] <= 3
    assert state["in_flight"] == 0


def test_returns_a_failure_record_when_an_outcome_is_lost() -> None:
    """Even if recording an outcome fails, the run still returns one record per request."""
    calls = itertools.count()

    def clock() -> float:
        """Work for the start time, then fail when the request finishes."""
        if next(calls) > 0:
            raise RuntimeError("clock broken")
        return 0.0

    runner = CassandraRequestRunner(FakeSession(), Mock(), 1, clock=clock)

    [record] = runner.run(_requests(1))

    assert (record.success, record.error) == (False, "NoResult")
    assert runner.failures == 1


def test_a_failing_request_log_does_not_lose_the_record() -> None:
    """A log that raises is reported, and the request's outcome is still returned."""
    log = Mock()
    log.record.side_effect = OSError("disk full")

    records = CassandraRequestRunner(FakeSession(), log, 2).run(_requests(3))

    assert [r.success for r in records] == [True, True, True]
