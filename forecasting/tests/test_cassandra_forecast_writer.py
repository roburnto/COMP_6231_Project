"""Tests for writing forecasts in batches with retries."""

from datetime import UTC, datetime

import pytest
from cassandra import OperationTimedOut
from cassandra.protocol import SyntaxException

from bixi_forecasting.adapters import cassandra_forecast_writer
from bixi_forecasting.adapters.cassandra_forecast_writer import CassandraForecastWriter
from bixi_forecasting.domain.forecast_row import ForecastRow

HOUR = datetime(2026, 8, 18, 10, tzinfo=UTC)
ROWS = [ForecastRow(f"s{i}", HOUR, 1.0, 2.0) for i in range(5)]


class FakeStatement:
    """Stands in for a prepared statement."""

    is_idempotent = False


class FakeSession:
    """Stands in for a session, preparing nothing."""

    def prepare(self, query: str) -> FakeStatement:
        """Return a statement.

        Args:
            query: Ignored.

        Returns:
            A fake statement.
        """
        return FakeStatement()


def fake_send(failures: dict[str, list[Exception]], calls: list[list[str]]):
    """Build a stand-in for execute_concurrent_with_args.

    Args:
        failures: Errors to give, in turn, for each station ID's row.
        calls: Station IDs of each call, appended to.

    Returns:
        The stand-in.
    """

    def send(session, statement, params, concurrency, raise_on_first_error):
        assert raise_on_first_error is False
        calls.append([p[0] for p in params])
        results = []
        for p in params:
            pending = failures.get(p[0], [])
            results.append((False, pending.pop(0)) if pending else (True, None))
        return results

    return send


def test_rows_go_in_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Five rows in batches of two take three calls, and all count as written."""
    calls: list[list[str]] = []
    monkeypatch.setattr(
        cassandra_forecast_writer, "execute_concurrent_with_args", fake_send({}, calls)
    )

    written = CassandraForecastWriter(FakeSession(), 4, batch_rows=2).write(ROWS)

    assert written == 5
    assert calls == [["s0", "s1"], ["s2", "s3"], ["s4"]]


def test_timed_out_rows_are_sent_again_after_a_growing_pause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the rows that timed out are retried, after 2 s and then 4 s."""
    calls: list[list[str]] = []
    pauses: list[float] = []
    failures = {"s1": [OperationTimedOut(), OperationTimedOut()]}
    monkeypatch.setattr(
        cassandra_forecast_writer, "execute_concurrent_with_args", fake_send(failures, calls)
    )

    CassandraForecastWriter(FakeSession(), 4, batch_rows=10, sleep=pauses.append).write(ROWS)

    assert calls == [["s0", "s1", "s2", "s3", "s4"], ["s1"], ["s1"]]
    assert pauses == [2.0, 4.0]


def test_a_row_that_keeps_timing_out_fails_the_write(monkeypatch: pytest.MonkeyPatch) -> None:
    """After the last retry the timeout is raised, so the run is not reported as written."""
    failures = {"s0": [OperationTimedOut()] * 3}
    monkeypatch.setattr(
        cassandra_forecast_writer, "execute_concurrent_with_args", fake_send(failures, [])
    )
    writer = CassandraForecastWriter(FakeSession(), 4, retries=2, sleep=lambda _: None)

    with pytest.raises(OperationTimedOut):
        writer.write(ROWS)


def test_an_error_retrying_cannot_fix_is_raised_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A bad statement is not sent again."""
    calls: list[list[str]] = []
    failures = {"s2": [SyntaxException(0, "bad", None)]}
    monkeypatch.setattr(
        cassandra_forecast_writer, "execute_concurrent_with_args", fake_send(failures, calls)
    )

    with pytest.raises(SyntaxException):
        CassandraForecastWriter(FakeSession(), 4, sleep=lambda _: None).write(ROWS)
    assert len(calls) == 1


def test_a_wrong_number_of_results_sends_the_whole_batch_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Idempotent inserts are sent again when the driver gives an extra result."""
    calls: list[list[str]] = []
    send = fake_send({}, calls)

    def extra_once(session, statement, params, concurrency, raise_on_first_error):
        results = send(session, statement, params, concurrency, raise_on_first_error)
        return results + [(True, None)] if len(calls) == 1 else results

    monkeypatch.setattr(cassandra_forecast_writer, "execute_concurrent_with_args", extra_once)
    pauses: list[float] = []

    written = CassandraForecastWriter(FakeSession(), 4, sleep=pauses.append).write(ROWS)

    assert written == 5
    assert len(calls) == 2 and calls[0] == calls[1]
    assert pauses == [2.0]


def test_a_count_that_never_matches_fails_the_write(monkeypatch: pytest.MonkeyPatch) -> None:
    """After the last retry the mismatch is raised, so the run is not reported as written."""
    send = fake_send({}, [])

    def always_extra(session, statement, params, concurrency, raise_on_first_error):
        return send(session, statement, params, concurrency, raise_on_first_error) + [(True, None)]

    monkeypatch.setattr(cassandra_forecast_writer, "execute_concurrent_with_args", always_extra)

    with pytest.raises(RuntimeError, match="results"):
        CassandraForecastWriter(FakeSession(), 4, retries=1, sleep=lambda _: None).write(ROWS)
