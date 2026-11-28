"""Runtime settings for a dispatch agent."""

import socket
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from bixi_common.domain.cassandra_config import CassandraConfig
from bixi_common.env_values import contact_points, deployment, positive_int, utc_time


@dataclass(frozen=True)
class AgentSettings:
    """How to reach Cassandra, how often to plan and how big the trucks are.

    Attributes:
        agent_id: Name this agent holds leases under.
        contact_points: Nodes used to discover the cluster.
        local_dc: Name of the data centre.
        keyspace: Keyspace holding the tables.
        deployment: Where the cluster runs, one device or laptops.
        results_dir: Directory for the request log and the run report.
        cycle_seconds: Time between the starts of two cycles.
        lease_ttl_seconds: Lease lifetime without renewal.
        truck_capacity: Bikes one truck carries.
        trucks_per_zone: Truck trips each zone has per cycle.
        risk_threshold: Projected bikes or docks below which a station is at risk.
        max_move_m: Longest move allowed, in metres.
        calls_per_zone: Contract-net calls a zone may post each cycle.
        tender_ttl_seconds: Lifetime of calls, bids and awards, and so the time before a
            station can be called for again.
        read_concurrency: Reads allowed in flight.
        request_timeout_seconds: Client-side timeout for each request.
        forecast_hour: A fixed forecast hour in UTC, or None for the current hour.
    """

    agent_id: str
    contact_points: tuple[str, ...]
    local_dc: str
    keyspace: str
    deployment: str
    results_dir: Path
    cycle_seconds: int
    lease_ttl_seconds: int
    truck_capacity: int
    trucks_per_zone: int
    risk_threshold: int
    max_move_m: int
    calls_per_zone: int
    tender_ttl_seconds: int
    read_concurrency: int
    request_timeout_seconds: int
    forecast_hour: datetime | None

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
    def from_env(cls, env: Mapping[str, str]) -> "AgentSettings":
        """Build settings from environment variables.

        Args:
            env: Environment variables to read from.

        Returns:
            The settings.

        Raises:
            ValueError: If CASSANDRA_CONTACT_POINTS is missing, a value is invalid, the
                lease would expire before the next cycle renews it, or a tender would
                expire before its call can be awarded.
        """
        points = contact_points(env)
        if not points:
            raise ValueError("CASSANDRA_CONTACT_POINTS must be set")
        cycle_seconds = positive_int(env, "AGENT_CYCLE_SECONDS", 10)
        lease_ttl_seconds = positive_int(env, "AGENT_LEASE_TTL_SECONDS", 30)
        if lease_ttl_seconds < 2 * cycle_seconds:
            raise ValueError("AGENT_LEASE_TTL_SECONDS must be at least twice AGENT_CYCLE_SECONDS")
        tender_ttl_seconds = positive_int(env, "AGENT_TENDER_TTL_SECONDS", 600)
        # A call is open for one cycle and awarded in the next, so it must outlive both.
        if tender_ttl_seconds < 3 * cycle_seconds:
            raise ValueError(
                "AGENT_TENDER_TTL_SECONDS must be at least three times AGENT_CYCLE_SECONDS"
            )
        forecast_hour = utc_time(env, "AGENT_FORECAST_HOUR")
        if forecast_hour is not None:
            forecast_hour = forecast_hour.replace(minute=0, second=0, microsecond=0)
        return cls(
            agent_id=env.get("AGENT_ID") or env.get("NODE_ID") or socket.gethostname(),
            contact_points=points,
            local_dc=env.get("CASSANDRA_LOCAL_DC", "dc1"),
            keyspace=env.get("CASSANDRA_KEYSPACE", "bixi"),
            deployment=deployment(env),
            results_dir=Path(env.get("RESULTS_DIR", "/results/task-5")),
            cycle_seconds=cycle_seconds,
            lease_ttl_seconds=lease_ttl_seconds,
            truck_capacity=positive_int(env, "AGENT_TRUCK_CAPACITY", 20),
            trucks_per_zone=positive_int(env, "AGENT_TRUCKS_PER_ZONE", 2),
            risk_threshold=positive_int(env, "AGENT_RISK_THRESHOLD", 3),
            max_move_m=positive_int(env, "AGENT_MAX_MOVE_M", 5000),
            calls_per_zone=positive_int(env, "AGENT_CALLS_PER_ZONE", 3),
            tender_ttl_seconds=tender_ttl_seconds,
            read_concurrency=positive_int(env, "AGENT_READ_CONCURRENCY", 32),
            request_timeout_seconds=positive_int(env, "CASSANDRA_REQUEST_TIMEOUT_SECONDS", 5),
            forecast_hour=forecast_hour,
        )
