"""Connection to the Cassandra cluster."""

from cassandra import ConsistencyLevel
from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile, Session
from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy

from bixi_collector.writer_settings import WriterSettings

# Each consistency level is an execution profile of the same name.
CONSISTENCY_LEVELS = {
    "ONE": ConsistencyLevel.ONE,
    "QUORUM": ConsistencyLevel.QUORUM,
    "ALL": ConsistencyLevel.ALL,
}


class CassandraConnection:
    """Opens and closes one driver cluster object."""

    def __init__(self, settings: WriterSettings) -> None:
        """Initialize the connection without connecting.

        Args:
            settings: Contact points, data centre, keyspace and timeout.
        """
        self._settings = settings
        self._cluster: Cluster | None = None

    def open(self) -> Session:
        """Connect to the cluster, closing any earlier connection first.

        Returns:
            A session in the configured keyspace, writing at QUORUM by default.

        Raises:
            Exception: Any driver error, such as no host being reachable.
        """
        self.close()
        profiles = {name: self._profile(level) for name, level in CONSISTENCY_LEVELS.items()} | {
            EXEC_PROFILE_DEFAULT: self._profile(ConsistencyLevel.QUORUM)
        }
        cluster = Cluster(
            list(self._settings.contact_points),
            execution_profiles=profiles,
            protocol_version=5,
        )
        try:
            session = cluster.connect(self._settings.keyspace)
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

    def _profile(self, level: int) -> ExecutionProfile:
        """Build a token-aware execution profile for one consistency level.

        Args:
            level: The driver's consistency level.

        Returns:
            The profile.
        """
        return ExecutionProfile(
            load_balancing_policy=TokenAwarePolicy(
                DCAwareRoundRobinPolicy(local_dc=self._settings.local_dc)
            ),
            consistency_level=level,
            request_timeout=self._settings.request_timeout_seconds,
        )
