"""Runtime settings for judging anomaly verdicts against BIXI's own later flags."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from bixi_common.domain.cassandra_config import CassandraConfig
from bixi_common.env_values import contact_points, deployment, positive_int


@dataclass(frozen=True)
class JudgeSettings:
    """Which model-compare report to judge, and over how long a window.

    Attributes:
        contact_points: Nodes used to discover the cluster.
        local_dc: Name of the data centre.
        keyspace: Keyspace holding the tables.
        deployment: Where the cluster runs, one device or laptops.
        results_dir: Directory holding the report to judge, and for the judge's own report.
        report: File name of the model-compare report, inside results_dir.
        window_hours: Hours after the verdicts in which a BIXI flag counts.
        read_concurrency: Reads allowed in flight.
        request_timeout_seconds: Client-side timeout for each request.
    """

    contact_points: tuple[str, ...]
    local_dc: str
    keyspace: str
    deployment: str
    results_dir: Path
    report: str
    window_hours: int
    read_concurrency: int
    request_timeout_seconds: int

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
    def from_env(cls, env: Mapping[str, str]) -> "JudgeSettings":
        """Build settings from environment variables.

        Args:
            env: Environment variables to read from.

        Returns:
            The settings.

        Raises:
            ValueError: If a required value is missing or a value is invalid.
        """
        points = contact_points(env)
        if not points:
            raise ValueError("CASSANDRA_CONTACT_POINTS must be set")
        report = env.get("JUDGE_REPORT", "").strip()
        if not report or "/" in report:
            raise ValueError("JUDGE_REPORT must name a model-compare report in RESULTS_DIR")
        return cls(
            contact_points=points,
            local_dc=env.get("CASSANDRA_LOCAL_DC", "dc1"),
            keyspace=env.get("CASSANDRA_KEYSPACE", "bixi"),
            deployment=deployment(env),
            results_dir=Path(env.get("RESULTS_DIR", "/results/task-5")),
            report=report,
            window_hours=positive_int(env, "JUDGE_WINDOW_HOURS", 24),
            read_concurrency=positive_int(env, "AGENT_READ_CONCURRENCY", 32),
            request_timeout_seconds=positive_int(env, "CASSANDRA_REQUEST_TIMEOUT_SECONDS", 10),
        )
