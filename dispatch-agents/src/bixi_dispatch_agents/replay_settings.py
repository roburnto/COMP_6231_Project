"""Runtime settings for scoring dispatch policies on a replayed window."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bixi_common.domain.cassandra_config import CassandraConfig
from bixi_common.env_values import contact_points, deployment, positive_int

TRUE_VALUES = ("1", "true", "yes")

MONTREAL = ZoneInfo("America/Montreal")


@dataclass(frozen=True)
class ReplaySettings:
    """Which window to replay, where the stations start, and the trucks every policy gets.

    Attributes:
        contact_points: Nodes used to discover the cluster.
        local_dc: Name of the data centre.
        keyspace: Keyspace holding the tables.
        deployment: Where the cluster runs, one device or laptops.
        results_dir: Directory for the report and the request log.
        start_at: UTC start of the replayed window.
        end_at: UTC end of the replayed window.
        state_at: UTC time of the snapshot the stations start from.
        cycle_minutes: Minutes between two planning cycles.
        handling_minutes: Minutes to load and unload a move, on top of driving.
        truck_speed_kmh: Average driving speed.
        truck_capacity: Bikes one truck carries.
        trucks_per_zone: Trucks each zone has.
        risk_threshold: Bikes or docks below which a station is at risk.
        max_move_m: Longest move allowed, in metres.
        calls_per_zone: Contract-net calls a zone may post each cycle.
        read_concurrency: Reads allowed in flight.
        request_timeout_seconds: Client-side timeout for each request.
        plan_review: Whether to add the agents with a model's review of each zone's plan as
            a fourth policy. It asks the hosted model, so it costs tokens.
    """

    contact_points: tuple[str, ...]
    local_dc: str
    keyspace: str
    deployment: str
    results_dir: Path
    start_at: datetime
    end_at: datetime
    state_at: datetime
    cycle_minutes: int
    handling_minutes: int
    truck_speed_kmh: int
    truck_capacity: int
    trucks_per_zone: int
    risk_threshold: int
    max_move_m: int
    calls_per_zone: int
    read_concurrency: int
    request_timeout_seconds: int
    plan_review: bool = False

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
    def from_env(cls, env: Mapping[str, str]) -> "ReplaySettings":
        """Build settings from environment variables.

        REPLAY_START, REPLAY_END and REPLAY_STATE_AT are ISO 8601 times, taken as Montreal
        local time when they have no offset.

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
        start_at = _local_time(env, "REPLAY_START")
        end_at = _local_time(env, "REPLAY_END")
        if end_at <= start_at:
            raise ValueError("REPLAY_END must be after REPLAY_START")
        return cls(
            contact_points=points,
            local_dc=env.get("CASSANDRA_LOCAL_DC", "dc1"),
            keyspace=env.get("CASSANDRA_KEYSPACE", "bixi"),
            deployment=deployment(env),
            results_dir=Path(env.get("RESULTS_DIR", "/results/task-5")),
            start_at=start_at,
            end_at=end_at,
            state_at=_local_time(env, "REPLAY_STATE_AT"),
            cycle_minutes=positive_int(env, "REPLAY_CYCLE_MINUTES", 10),
            handling_minutes=positive_int(env, "REPLAY_HANDLING_MINUTES", 10),
            truck_speed_kmh=positive_int(env, "REPLAY_TRUCK_SPEED_KMH", 20),
            truck_capacity=positive_int(env, "AGENT_TRUCK_CAPACITY", 20),
            trucks_per_zone=positive_int(env, "AGENT_TRUCKS_PER_ZONE", 2),
            risk_threshold=positive_int(env, "AGENT_RISK_THRESHOLD", 3),
            max_move_m=positive_int(env, "AGENT_MAX_MOVE_M", 5000),
            calls_per_zone=positive_int(env, "AGENT_CALLS_PER_ZONE", 3),
            read_concurrency=positive_int(env, "AGENT_READ_CONCURRENCY", 32),
            request_timeout_seconds=positive_int(env, "CASSANDRA_REQUEST_TIMEOUT_SECONDS", 5),
            plan_review=env.get("REPLAY_PLAN_REVIEW", "").strip().lower() in TRUE_VALUES,
        )


def _local_time(env: Mapping[str, str], name: str) -> datetime:
    """Read a required time, as Montreal local time when it has no offset.

    Args:
        env: Environment variables to read from.
        name: Name of the variable.

    Returns:
        The time in UTC.

    Raises:
        ValueError: If the variable is missing or not an ISO 8601 time.
    """
    raw = env.get(name)
    if not raw:
        raise ValueError(f"{name} must be set")
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None:
        value = value.replace(tzinfo=MONTREAL)
    return value.astimezone(UTC)
