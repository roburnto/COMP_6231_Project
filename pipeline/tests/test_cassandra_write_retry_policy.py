"""Tests for bounded write retries that preserve quorum consistency."""

import pytest
from cassandra import ConsistencyLevel, WriteType
from cassandra.query import SimpleStatement

from bixi_pipeline.adapters.cassandra_write_retry_policy import CassandraWriteRetryPolicy


@pytest.mark.parametrize("retry_num", [0, 1, 2])
@pytest.mark.parametrize("write_type", [WriteType.SIMPLE, WriteType.UNLOGGED_BATCH])
def test_idempotent_insert_retries_at_the_original_consistency(
    retry_num: int, write_type: int
) -> None:
    """A partial acknowledgement cannot lower the write's consistency requirement."""
    policy = CassandraWriteRetryPolicy()
    query = SimpleStatement("INSERT INTO stations (station_id) VALUES ('1')", is_idempotent=True)

    decision = policy.on_write_timeout(query, ConsistencyLevel.QUORUM, write_type, 2, 1, retry_num)

    assert decision == (policy.RETRY_NEXT_HOST, ConsistencyLevel.QUORUM)


def test_persistent_write_failure_is_propagated() -> None:
    """Three exhausted retries fail the task instead of looping or ignoring the write."""
    policy = CassandraWriteRetryPolicy()
    query = SimpleStatement("INSERT INTO stations (station_id) VALUES ('1')", is_idempotent=True)

    decision = policy.on_write_timeout(query, ConsistencyLevel.QUORUM, WriteType.SIMPLE, 2, 1, 3)

    assert decision == (policy.RETHROW, None)


def test_non_idempotent_writes_are_not_retried() -> None:
    """An unmarked write keeps the driver's original failure behavior."""
    policy = CassandraWriteRetryPolicy()
    query = SimpleStatement("UPDATE example SET value = value + 1 WHERE id = 1")

    decision = policy.on_write_timeout(query, ConsistencyLevel.QUORUM, WriteType.SIMPLE, 2, 1, 0)

    assert decision == (policy.RETHROW, None)


def test_counter_writes_are_not_retried_even_if_marked() -> None:
    """Counter operations can double count and must not use the insert retry path."""
    policy = CassandraWriteRetryPolicy()
    query = SimpleStatement("UPDATE example SET value = value + 1 WHERE id = 1", is_idempotent=True)

    decision = policy.on_write_timeout(query, ConsistencyLevel.QUORUM, WriteType.COUNTER, 2, 1, 0)

    assert decision == (policy.RETHROW, None)
