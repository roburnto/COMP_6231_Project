"""Tests for CassandraSink."""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock

import pytest
from cassandra.query import UNSET_VALUE

from bixi_collector.adapters.cassandra_request_runner import CassandraRequestRunner
from bixi_collector.adapters.cassandra_sink import CassandraSink, write_timestamp
from bixi_collector.adapters.cassandra_write_error import CassandraWriteError
from bixi_collector.domain.snapshot import Snapshot
from fake_session import FakeSession

FETCHED_AT = datetime(2026, 11, 10, 13, 8, 30, 582071, tzinfo=UTC)
REPORTED = 1794315377


def _snapshot(fetched_at: datetime = FETCHED_AT, **reports: int) -> Snapshot:
    """Build a station_status snapshot with one entry per station ID and report time."""
    stations = [
        {
            "station_id": station_id,
            "num_bikes_available": 3,
            "num_docks_available": 7,
            "is_installed": 1,
            "is_renting": 1,
            "is_returning": 1,
            "last_reported": reported,
        }
        for station_id, reported in reports.items()
    ]
    return Snapshot("station_status", fetched_at, {"data": {"stations": stations}})


def _sink(session: FakeSession) -> CassandraSink:
    """Build a sink over a fake session."""
    return CassandraSink(session, CassandraRequestRunner(session, Mock(), concurrency=4))


def _history(session: FakeSession) -> list[tuple]:
    """Return the history inserts sent so far."""
    return [e for e in session.executed if "station_status_history" in e[0]]


def _latest(session: FakeSession) -> list[tuple]:
    """Return the latest-state upserts sent so far."""
    return [e for e in session.executed if "station_status_latest" in e[0]]


def test_ignores_other_feeds() -> None:
    """Only station_status and system_alerts are written."""
    session = FakeSession()

    _sink(session).write(Snapshot("station_information", FETCHED_AT, {"data": {}}))

    assert session.executed == []


def test_writes_history_and_latest_at_quorum() -> None:
    """Each station gets one history row and one latest row, written at QUORUM."""
    session = FakeSession()

    _sink(session).write(_snapshot(s1=REPORTED))

    [(_, history, history_level)] = _history(session)
    [(_, latest, latest_level)] = _latest(session)
    reported_at = datetime.fromtimestamp(REPORTED, UTC)
    timestamp = write_timestamp(FETCHED_AT)
    assert history == ("s1", date(2026, 11, 10), reported_at, 3, 7, True, True, True, timestamp)
    assert latest == ("s1", reported_at, FETCHED_AT, 3, 7, True, True, True, timestamp)
    assert history_level == latest_level == "QUORUM"


def test_write_timestamp_is_the_fetch_time_in_microseconds() -> None:
    """An older snapshot carries an older write time, so it cannot overwrite newer state."""
    assert write_timestamp(datetime(1970, 1, 1, 0, 0, 1, 5, tzinfo=UTC)) == 1_000_005


def test_statements_are_marked_idempotent() -> None:
    """Both inserts can be retried safely."""
    session = FakeSession()
    sink = _sink(session)

    assert sink._history.is_idempotent and sink._latest.is_idempotent


def test_epoch_report_updates_only_latest() -> None:
    """A station reporting near 1970 has no history row but still updates latest state."""
    session = FakeSession()

    _sink(session).write(_snapshot(s1=3600))

    assert _history(session) == []
    [(_, latest, _)] = _latest(session)
    assert latest[1] is UNSET_VALUE
    assert latest[2] == FETCHED_AT


def test_unchanged_stations_only_update_latest() -> None:
    """A later poll with the same report time rewrites latest but not history."""
    session = FakeSession()
    sink = _sink(session)

    sink.write(_snapshot(s1=REPORTED, s2=REPORTED))
    sink.write(_snapshot(FETCHED_AT + timedelta(seconds=10), s1=REPORTED, s2=REPORTED + 60))

    assert [e[1][0] for e in _history(session)] == ["s1", "s2", "s2"]
    assert len(_latest(session)) == 4


def test_replaying_twice_leaves_row_counts_unchanged() -> None:
    """Rows are keyed by report time, so a second replay overwrites the same rows."""
    session = FakeSession()
    snapshots = [
        _snapshot(FETCHED_AT, s1=REPORTED, s2=REPORTED),
        _snapshot(FETCHED_AT + timedelta(seconds=10), s1=REPORTED + 30, s2=REPORTED),
    ]

    for _ in range(2):
        sink = _sink(session)
        for snapshot in snapshots:
            sink.write(snapshot)
        counts = {table: len(rows) for table, rows in session.tables.items()}
        assert counts == {"station_status_history": 3, "station_status_latest": 2}


def test_failed_writes_raise_and_are_retried() -> None:
    """A failed history write raises, and the station is written again on the next snapshot."""
    failing = {"on": True}
    session = FakeSession(fail=lambda cql, *_: failing["on"] and "history" in cql)
    sink = _sink(session)

    with pytest.raises(CassandraWriteError):
        sink.write(_snapshot(s1=REPORTED))
    failing["on"] = False
    sink.write(_snapshot(FETCHED_AT + timedelta(seconds=10), s1=REPORTED))

    assert len(_history(session)) == 2
    assert len(session.tables["station_status_history"]) == 1


def test_missing_values_are_unset_not_null() -> None:
    """Absent flags bind as unset, so Cassandra writes no tombstone cells."""
    session = FakeSession()
    snapshot = Snapshot(
        "station_status",
        FETCHED_AT,
        {"data": {"stations": [{"station_id": "s1", "last_reported": REPORTED}]}},
    )

    _sink(session).write(snapshot)

    [(_, history, _)] = _history(session)
    [(_, latest, _)] = _latest(session)
    assert history[3:8] == (UNSET_VALUE,) * 5
    assert latest[3:8] == (UNSET_VALUE,) * 5
    assert None not in history and None not in latest


def _alerts(fetched_at: datetime, *alerts: dict) -> Snapshot:
    """Build a system_alerts snapshot holding the given entries."""
    return Snapshot("system_alerts", fetched_at, {"data": {"alerts": list(alerts)}})


def test_alerts_replace_the_stored_list_at_the_fetch_time() -> None:
    """The partition is cleared one microsecond before the snapshot's alerts are written."""
    session = FakeSession()

    _sink(session).write(
        _alerts(FETCHED_AT, {"alert_id": "a1", "station_ids": ["s1"], "summary": "Closed"})
    )

    [(clear_cql, clear, level), (insert_cql, insert, _)] = session.executed
    timestamp = write_timestamp(FETCHED_AT)
    assert clear_cql.startswith("DELETE FROM system_alerts")
    assert clear == (timestamp - 1, "system_alerts") and level == "QUORUM"
    assert insert_cql.startswith("INSERT INTO system_alerts")
    assert insert[:4] == ("system_alerts", "a1", UNSET_VALUE, {"s1"})
    assert insert[4] == "Closed" and insert[-1] == timestamp


def test_empty_alert_list_only_clears() -> None:
    """When BIXI drops every alert, the stored list is cleared."""
    session = FakeSession()

    _sink(session).write(_alerts(FETCHED_AT))

    [(cql, _, _)] = session.executed
    assert cql.startswith("DELETE FROM system_alerts")


def test_failed_alert_write_raises() -> None:
    """A failed alert write is reported like a failed status write."""
    session = FakeSession(fail=lambda cql, *_: "system_alerts" in cql)

    with pytest.raises(CassandraWriteError):
        _sink(session).write(_alerts(FETCHED_AT, {"alert_id": "a1"}))
