"""Tests for reading history again when the driver gives a wrong number of results."""

from types import SimpleNamespace

import pytest

from bixi_forecasting.adapters import cassandra_history_reader
from bixi_forecasting.adapters.cassandra_history_reader import CassandraHistoryReader


class FakeSession:
    """Stands in for a session, preparing nothing."""

    def prepare(self, query: str) -> str:
        """Return the query.

        Args:
            query: The CQL.

        Returns:
            The query.
        """
        return query


def test_a_wrong_number_of_results_is_read_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """An extra result on the first try gives a second read, and the second answer is used."""
    tries: list[int] = []
    row = SimpleNamespace(weekday=1, hour=2, avg_departures=3.0, avg_arrivals=4.0)

    def send(session, statement, params, concurrency):
        tries.append(len(params))
        good = [(True, [row]) for _ in params]
        return good + [(True, [])] if len(tries) == 1 else good

    monkeypatch.setattr(cassandra_history_reader, "execute_concurrent_with_args", send)

    demand = CassandraHistoryReader(FakeSession(), 4).stored_demand(["a", "b"])

    assert tries == [2, 2]
    assert demand == {"a": [(1, 2, 3.0, 4.0)], "b": [(1, 2, 3.0, 4.0)]}


def test_a_count_that_never_matches_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """After every try the mismatch is raised instead of mixing up stations."""

    def send(session, statement, params, concurrency):
        return [(True, [])] * (len(params) + 1)

    monkeypatch.setattr(cassandra_history_reader, "execute_concurrent_with_args", send)

    with pytest.raises(RuntimeError, match="results"):
        CassandraHistoryReader(FakeSession(), 4).stored_demand(["a"])
