"""Runtime settings for node control."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from bixi_common.domain.cassandra_config import CassandraConfig
from bixi_common.env_values import contact_points, positive_int


@dataclass(frozen=True)
class ControlSettings:
    """Which node this is, how to serve, and how to reach Cassandra and Docker.

    Attributes:
        node_number: The node's number, as in its container names.
        node_id: The node's ID in node_registry.
        port: Port the service listens on.
        bind_address: Address the service listens on, 127.0.0.1 where the machine's network is a
            LAN, so only the tailnet or the machine itself can reach it.
        public_url: The URL a browser uses to reach it, announced in node_registry, or None.
        protected: Whether this node runs the Ray head and seed.
        allow_leave: Whether this node may leave the ring from the console, for live scaling.
        contact_points: Nodes used to discover the cluster.
        local_dc: Name of the data centre.
        keyspace: Keyspace holding node_registry.
        results_dir: Folder for the audit log.
        docker_socket: Path of Docker's socket.
    """

    node_number: str
    node_id: str
    port: int
    bind_address: str
    public_url: str | None
    protected: bool
    allow_leave: bool
    contact_points: tuple[str, ...]
    local_dc: str
    keyspace: str
    results_dir: Path
    docker_socket: str

    @property
    def cassandra(self) -> CassandraConfig:
        """The connection settings, as the shared connection takes them."""
        return CassandraConfig(
            contact_points=self.contact_points,
            local_dc=self.local_dc,
            keyspace=self.keyspace,
            request_timeout_seconds=5,
        )

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "ControlSettings":
        """Build settings from environment variables.

        Args:
            env: Environment variables to read from.

        Returns:
            The settings.

        Raises:
            ValueError: If NODE_NUMBER or CASSANDRA_CONTACT_POINTS is missing, or a value is
                invalid.
        """
        number = env.get("NODE_NUMBER", "").strip()
        if not number.isdigit():
            raise ValueError("NODE_NUMBER must be set to the node's number")
        points = contact_points(env)
        if not points:
            raise ValueError("CASSANDRA_CONTACT_POINTS must be set")
        port = positive_int(env, "CONTROL_PORT", 8095)
        node_ip = env.get("NODE_IP", "").strip()
        if node_ip == "pending":
            node_ip = ""
        public_url = env.get("CONTROL_PUBLIC_URL", "").strip() or (
            f"http://{node_ip}:{port}" if node_ip else None
        )
        protected = env.get("CONTROL_PROTECTED", "").strip().lower()
        if protected not in ("", "true", "false"):
            raise ValueError("CONTROL_PROTECTED must be true, false or empty")
        # By default a node is protected when it is the one RAY_ADDRESS names, the head.
        ray_host = env.get("RAY_ADDRESS", "").split("://")[-1].rsplit(":", 1)[0]
        return cls(
            node_number=number,
            node_id=env.get("NODE_ID", "").strip() or f"node-{number}",
            port=port,
            bind_address=env.get("CONTROL_BIND_ADDRESS", "").strip() or "0.0.0.0",
            public_url=public_url,
            protected=protected == "true"
            or (protected == "" and bool(node_ip) and ray_host == node_ip),
            allow_leave=env.get("CONTROL_ALLOW_LEAVE", "").strip().lower() == "true",
            contact_points=points,
            local_dc=env.get("CASSANDRA_LOCAL_DC", "dc1"),
            keyspace=env.get("CASSANDRA_KEYSPACE", "bixi"),
            results_dir=Path(env.get("RESULTS_DIR", "/results/demo")),
            docker_socket=env.get("DOCKER_SOCKET", "/var/run/docker.sock"),
        )
