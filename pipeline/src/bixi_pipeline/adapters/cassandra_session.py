"""Opening Cassandra sessions."""

from collections.abc import Iterator
from contextlib import contextmanager

from cassandra import ConsistencyLevel
from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile, Session
from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy

from bixi_pipeline.adapters.cassandra_write_retry_policy import CassandraWriteRetryPolicy
from bixi_pipeline.domain.cassandra_config import CassandraConfig

_REQUEST_TIMEOUT_SECONDS = 60


@contextmanager
def open_session(config: CassandraConfig) -> Iterator[Session]:
    """Connect to the cluster for the duration of a block.

    Args:
        config: How to connect.

    Yields:
        A session that writes at QUORUM.
    """
    profile = ExecutionProfile(
        load_balancing_policy=TokenAwarePolicy(DCAwareRoundRobinPolicy(local_dc=config.local_dc)),
        consistency_level=ConsistencyLevel.QUORUM,
        request_timeout=_REQUEST_TIMEOUT_SECONDS,
        retry_policy=CassandraWriteRetryPolicy(),
    )
    cluster = Cluster(
        list(config.contact_points),
        execution_profiles={EXEC_PROFILE_DEFAULT: profile},
        protocol_version=5,
    )
    try:
        yield cluster.connect(config.keyspace)
    finally:
        cluster.shutdown()
