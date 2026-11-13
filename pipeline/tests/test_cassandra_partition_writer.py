"""Tests for bounded batches using the real driver's routing keys and encodings."""

from datetime import date
from unittest.mock import Mock, patch

import pytest
from cassandra.cqltypes import Int32Type, SimpleDateType, UTF8Type
from cassandra.protocol import ColumnMetadata
from cassandra.query import BatchStatement, BatchType, PreparedStatement

from bixi_pipeline.adapters.cassandra_partition_writer import CassandraPartitionWriter


def _prepared() -> PreparedStatement:
    """Create the driver's metadata for a station-day insert."""
    statement = PreparedStatement(
        column_metadata=[
            ColumnMetadata("bixi", "example", "station_id", UTF8Type),
            ColumnMetadata("bixi", "example", "day", SimpleDateType),
            ColumnMetadata("bixi", "example", "value", Int32Type),
        ],
        query_id=b"test",
        routing_key_indexes=[0, 1],
        query="INSERT INTO example (station_id, day, value) VALUES (?, ?, ?)",
        keyspace="bixi",
        protocol_version=5,
        result_metadata=[],
        result_metadata_id=None,
    )
    statement.is_idempotent = True
    return statement


def _write(partitions: list[list[tuple]]) -> tuple[PreparedStatement, list]:
    """Capture requests after the real driver binds their parameters."""
    statement = _prepared()
    requests = []
    with patch(
        "bixi_pipeline.adapters.cassandra_partition_writer.execute_concurrent",
        side_effect=lambda session, values, **kwargs: requests.extend(values),
    ):
        CassandraPartitionWriter(Mock(), 8).write(statement, partitions)
    return statement, requests


def test_large_partition_is_split_and_other_keys_remain_separate() -> None:
    """Batches are small, keep all rows, and never span stations or dates."""
    first = [("1", date(2026, 7, 1), value) for value in range(65)]
    other_station = [("2", date(2026, 7, 1), 1)]
    other_day = [("1", date(2026, 7, 2), 1)]

    statement, requests = _write([first, other_station, other_day])

    assert len(requests) == 5
    batches = [request for request, _ in requests if isinstance(request, BatchStatement)]
    assert [len(batch) for batch in batches] == [32, 32]
    assert all(batch.batch_type == BatchType.UNLOGGED for batch in batches)
    assert all(request.is_idempotent for request, _ in requests)
    assert [request.routing_key for request, _ in requests] == [
        statement.bind(first[0]).routing_key,
        statement.bind(first[0]).routing_key,
        statement.bind(first[0]).routing_key,
        statement.bind(other_station[0]).routing_key,
        statement.bind(other_day[0]).routing_key,
    ]


def test_mixed_partition_group_is_rejected() -> None:
    """An accidental cross-partition batch cannot reach Cassandra."""
    with pytest.raises(ValueError, match="one complete partition key"):
        _write([[("1", date(2026, 7, 1), 1), ("2", date(2026, 7, 1), 2)]])


def test_empty_partitions_send_no_requests() -> None:
    """An empty group does not create an invalid empty batch."""
    assert _write([[]])[1] == []
