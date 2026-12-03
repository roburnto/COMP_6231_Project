"""Runtime settings for the dispatch board."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from bixi_common.domain.cassandra_config import CassandraConfig
from bixi_common.env_values import contact_points, deployment, positive_int, utc_time


@dataclass(frozen=True)
class BoardSettings:
    """How to reach Cassandra, how to serve the page and where to log requests.

    Attributes:
        contact_points: Nodes used to discover the cluster.
        local_dc: Name of the data centre.
        keyspace: Keyspace holding the tables.
        deployment: Where the cluster runs, one device or laptops.
        results_dir: Directory for the request log.
        port: Port the page is served on.
        refresh_seconds: Time between refreshes.
        top: Stations shown on the page.
        read_concurrency: Reads allowed in flight.
        request_timeout_seconds: Client-side timeout for each read.
        forecast_hour: A fixed forecast hour in UTC, or None for the current hour.
        cluster_refresh_seconds: Time between Cluster View refreshes.
        ray_dashboard_url: The Ray dashboard on the head named by RAY_ADDRESS, or None.
        node_ip: This node's own address, announced so pages can name ring hosts, or None.
        basemap: The street map's PMTiles file, which may not exist in images built without it.
        node_label: A friendly name for this node on the pages, such as "Node 1 (PC)", or None.
    """

    contact_points: tuple[str, ...]
    local_dc: str
    keyspace: str
    deployment: str
    results_dir: Path
    port: int
    refresh_seconds: int
    top: int
    read_concurrency: int
    request_timeout_seconds: int
    forecast_hour: datetime | None
    cluster_refresh_seconds: int = 2
    ray_dashboard_url: str | None = None
    node_ip: str | None = None
    node_label: str | None = None
    basemap: Path = Path("/opt/basemap/montreal.pmtiles")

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
    def from_env(cls, env: Mapping[str, str]) -> "BoardSettings":
        """Build settings from environment variables.

        Args:
            env: Environment variables to read from.

        Returns:
            The settings.

        Raises:
            ValueError: If CASSANDRA_CONTACT_POINTS is missing or a value is invalid.
        """
        points = contact_points(env)
        if not points:
            raise ValueError("CASSANDRA_CONTACT_POINTS must be set")
        forecast_hour = utc_time(env, "BOARD_FORECAST_HOUR")
        if forecast_hour is not None:
            forecast_hour = forecast_hour.replace(minute=0, second=0, microsecond=0)
        return cls(
            contact_points=points,
            local_dc=env.get("CASSANDRA_LOCAL_DC", "dc1"),
            keyspace=env.get("CASSANDRA_KEYSPACE", "bixi"),
            deployment=deployment(env),
            results_dir=Path(env.get("RESULTS_DIR", "/results/task-2")),
            port=positive_int(env, "BOARD_PORT", 8080),
            refresh_seconds=positive_int(env, "BOARD_REFRESH_SECONDS", 10),
            top=positive_int(env, "BOARD_TOP", 25),
            read_concurrency=positive_int(env, "BOARD_READ_CONCURRENCY", 64),
            request_timeout_seconds=positive_int(env, "CASSANDRA_REQUEST_TIMEOUT_SECONDS", 5),
            forecast_hour=forecast_hour,
            cluster_refresh_seconds=positive_int(env, "CLUSTER_REFRESH_SECONDS", 2),
            ray_dashboard_url=_dashboard_url(env),
            node_ip=env.get("NODE_IP", "").strip() or None,
            node_label=env.get("NODE_LABEL", "").strip() or None,
            basemap=Path(env.get("BOARD_BASEMAP", "").strip() or "/opt/basemap/montreal.pmtiles"),
        )


def _dashboard_url(env: Mapping[str, str]) -> str | None:
    """Find the Ray dashboard on the head that RAY_ADDRESS names.

    Args:
        env: Environment variables to read from.

    Returns:
        The dashboard's base URL, or None if RAY_ADDRESS is unset or names no host.

    Raises:
        ValueError: If RAY_DASHBOARD_PORT is invalid.
    """
    address = env.get("RAY_ADDRESS", "").strip()
    port = positive_int(env, "RAY_DASHBOARD_PORT", 8265)
    host = address.split("://")[-1].rsplit(":", 1)[0]
    if not host or host == "auto":
        return None
    return f"http://{host}:{port}"
