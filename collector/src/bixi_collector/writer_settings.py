"""Runtime settings for writing to Cassandra."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from bixi_collector.env_values import positive_int

DEPLOYMENTS = ("one-device", "laptops")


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
        points = tuple(p.strip() for p in env.get("CASSANDRA_CONTACT_POINTS", "").split(","))
        points = tuple(p for p in points if p)
        if not points:
            return None
        deployment = env.get("BIXI_DEPLOYMENT", "one-device")
        if deployment not in DEPLOYMENTS:
            raise ValueError(f"BIXI_DEPLOYMENT must be one of {DEPLOYMENTS}, got {deployment!r}")
        return cls(
            contact_points=points,
            local_dc=env.get("CASSANDRA_LOCAL_DC", "dc1"),
            keyspace=env.get("CASSANDRA_KEYSPACE", "bixi"),
            concurrency=positive_int(env, "CASSANDRA_WRITE_CONCURRENCY", 32),
            request_timeout_seconds=positive_int(env, "CASSANDRA_REQUEST_TIMEOUT_SECONDS", 10),
            results_dir=Path(env.get("RESULTS_DIR", "/results/task-2")),
            deployment=deployment,
        )
