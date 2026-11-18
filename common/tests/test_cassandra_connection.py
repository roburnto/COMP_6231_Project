"""Tests for CassandraConnection's execution profiles."""

from cassandra import ConsistencyLevel
from cassandra.cluster import EXEC_PROFILE_DEFAULT

from bixi_common.adapters.cassandra_connection import CassandraConnection
from bixi_common.domain.cassandra_config import CassandraConfig

CONFIG = CassandraConfig(("cassandra-1",), "dc1", "bixi", request_timeout_seconds=5)


def test_one_profile_per_level_with_quorum_as_default() -> None:
    """Callers pick a level by profile name, and unnamed requests use QUORUM."""
    profiles = CassandraConnection(CONFIG).profiles()

    assert profiles["ONE"].consistency_level == ConsistencyLevel.ONE
    assert profiles["QUORUM"].consistency_level == ConsistencyLevel.QUORUM
    assert profiles["ALL"].consistency_level == ConsistencyLevel.ALL
    assert profiles[EXEC_PROFILE_DEFAULT].consistency_level == ConsistencyLevel.QUORUM
    assert {p.request_timeout for p in profiles.values()} == {5}


def test_close_without_open_does_nothing() -> None:
    """Closing a connection that never opened is safe."""
    CassandraConnection(CONFIG).close()
