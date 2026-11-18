"""Connection to the Cassandra cluster."""

from cassandra import ConsistencyLevel
from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile, Session
from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy

from bixi_common.domain.cassandra_config import CassandraConfig

# Each consistency level is an execution profile of the same name.
CONSISTENCY_LEVELS = {
    "ONE": ConsistencyLevel.ONE,
    "QUORUM": ConsistencyLevel.QUORUM,
    "ALL": ConsistencyLevel.ALL,
}


class CassandraConnection:
    """Opens and closes one driver cluster object."""

    def __init__(self, config: CassandraConfig) -> None:
        """Initialize the connection without connecting.

        Args:
            config: Contact points, data centre, keyspace and timeout.
        """
        self._config = config
        self._cluster: Cluster | None = None

    def open(self) -> Session:
        """Connect to the cluster, closing any earlier connection first.

        Returns:
            A session in the configured keyspace, using QUORUM by default, with one execution
            profile per consistency level.

        Raises:
            Exception: Any driver error, such as no host being reachable.
        """
        self.close()
        cluster = Cluster(
            list(self._config.contact_points),
            execution_profiles=self.profiles(),
            protocol_version=5,
        )
        try:
            session = cluster.connect(self._config.keyspace)
        except Exception:
            cluster.shutdown()
            raise
        self._cluster = cluster
        return session

    def close(self) -> None:
        """Close the connection, if it is open."""
        if self._cluster is not None:
            self._cluster.shutdown()
            self._cluster = None

    def profiles(self) -> dict[object, ExecutionProfile]:
        """Build the execution profiles the session uses.

        Returns:
            One token-aware profile per consistency level name, plus QUORUM as the default.
        """
        named: dict[object, ExecutionProfile] = {
            name: self._profile(level) for name, level in CONSISTENCY_LEVELS.items()
        }
        named[EXEC_PROFILE_DEFAULT] = self._profile(ConsistencyLevel.QUORUM)
        return named

    def _profile(self, level: int) -> ExecutionProfile:
        """Build a token-aware execution profile for one consistency level.

        Args:
            level: The driver's consistency level.

        Returns:
            The profile.
        """
        return ExecutionProfile(
            load_balancing_policy=TokenAwarePolicy(
                DCAwareRoundRobinPolicy(local_dc=self._config.local_dc)
            ),
            consistency_level=level,
            request_timeout=self._config.request_timeout_seconds,
        )
