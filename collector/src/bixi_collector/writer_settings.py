"""Runtime settings for writing to Cassandra."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from bixi_common.domain.cassandra_config import CassandraConfig
from bixi_common.env_values import contact_points, deployment, positive_int


@dataclass(frozen=True)
class WriterSettings:
    """How to reach Cassandra and where to keep results.

    Attributes:
        contact_points: Nodes used to discover the cluster.
        local_dc: Name of the data centre.
        keyspace: Keyspace holding the tables.
        concurrency: Requests allowed in flight.
        request_timeout_seconds: Client-side timeout for each request.
        results_dir: Directory for request logs and reports.
        deployment: Where the cluster runs, one device or laptops.
    """

    contact_points: tuple[str, ...]
    local_dc: str
    keyspace: str
    concurrency: int
    request_timeout_seconds: int
    results_dir: Path
    deployment: str

    @property
    def cassandra(self) -> CassandraConfig:
        """The connection settings, as the shared connection takes them."""
        return CassandraConfig(
            contact_points=self.contact_points,
            local_dc=self.local_dc,
            keyspace=self.keyspace,
            request_timeout_seconds=self.request_timeout_seconds,
        )

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "WriterSettings | None":
        """Build settings from environment variables, if Cassandra is configured.

        Args:
            env: Environment variables to read from.

        Returns:
            The settings, or None if CASSANDRA_CONTACT_POINTS is not set.

        Raises:
            ValueError: If a value is invalid.
        """
        points = contact_points(env)
        if not points:
            return None
        return cls(
            contact_points=points,
            local_dc=env.get("CASSANDRA_LOCAL_DC", "dc1"),
            keyspace=env.get("CASSANDRA_KEYSPACE", "bixi"),
            concurrency=positive_int(env, "CASSANDRA_WRITE_CONCURRENCY", 32),
            request_timeout_seconds=positive_int(env, "CASSANDRA_REQUEST_TIMEOUT_SECONDS", 10),
            results_dir=Path(env.get("RESULTS_DIR", "/results/task-2")),
            deployment=deployment(env),
        )
