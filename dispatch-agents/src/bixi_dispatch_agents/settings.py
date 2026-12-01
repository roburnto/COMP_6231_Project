"""Runtime settings for a dispatch agent."""

import socket
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from bixi_common.domain.cassandra_config import CassandraConfig
from bixi_common.env_values import contact_points, deployment, positive_int, utc_time

from bixi_dispatch_agents.domain.model_offer import HOSTED, KINDS, LOCAL

DEFAULT_HOSTED_URL = "https://openrouter.ai/api/v1"
# The hosted model is tried first, so a node with a key uses it even if a local model runs.
DEFAULT_ORDER = (HOSTED, LOCAL)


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
        anomaly_cycle_seconds: Time between anomaly cycles.
        anomaly_max_suspects: Most suspects this agent claims and investigates per cycle.
        anomaly_candidates: Most suspects the rules pick per cycle, for all agents to share.
        anomaly_claim_ttl_seconds: How long a claim on a suspect lasts while it is
            investigated, after which another agent may take it.
        anomaly_stuck_hours: Hours without a report after which a station is stuck.
        anomaly_quiet_hours: Hours without a report after which a busy station is suspect.
        anomaly_busy_trips: Forecast trips in the hour that make a station busy.
        llm_url: Where this node's local model is reached from other nodes, or None.
        llm_model: Name of the local model.
        llm_timeout_seconds: Longest wait for one model reply.
        llm_max_steps: Most model requests per suspect.
        hosted_llm_url: Base URL of an OpenAI-compatible API, such as OpenRouter.
        hosted_llm_model: Name of the hosted model, or None to use no hosted model.
        hosted_llm_api_key: Key for the hosted API, kept out of the settings' text form.
        llm_order: Kinds of model to try, in order, from "local" and "hosted".
        compare_models: Hosted models the comparison command runs side by side.
        compare_suspects: Most suspects each model is asked about in a comparison.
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
    anomaly_cycle_seconds: int
    anomaly_max_suspects: int
    anomaly_stuck_hours: int
    anomaly_quiet_hours: int
    anomaly_busy_trips: int
    llm_url: str | None
    llm_model: str
    llm_timeout_seconds: int
    llm_max_steps: int
    hosted_llm_url: str = DEFAULT_HOSTED_URL
    hosted_llm_model: str | None = None
    hosted_llm_api_key: str | None = field(default=None, repr=False)
    llm_order: tuple[str, ...] = DEFAULT_ORDER
    anomaly_candidates: int = 30
    anomaly_claim_ttl_seconds: int = 600
    compare_models: tuple[str, ...] = ()
    compare_suspects: int = 10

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
                lease would expire before the next cycle renews it, a tender would
                expire before its call can be awarded, a busy station would count as
                stuck before it counts as quiet, or LLM_ORDER names an unknown kind or
                repeats one.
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
        stuck_hours = positive_int(env, "ANOMALY_STUCK_HOURS", 24)
        quiet_hours = positive_int(env, "ANOMALY_QUIET_HOURS", 3)
        if quiet_hours >= stuck_hours:
            raise ValueError("ANOMALY_QUIET_HOURS must be less than ANOMALY_STUCK_HOURS")
        order = tuple(k.strip() for k in env.get("LLM_ORDER", ",".join(DEFAULT_ORDER)).split(","))
        if len(set(order)) != len(order) or not set(order) <= set(KINDS):
            raise ValueError("LLM_ORDER must list local and hosted, each at most once")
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
            anomaly_cycle_seconds=positive_int(env, "ANOMALY_CYCLE_SECONDS", 60),
            anomaly_max_suspects=positive_int(env, "ANOMALY_MAX_SUSPECTS", 3),
            anomaly_stuck_hours=stuck_hours,
            anomaly_quiet_hours=quiet_hours,
            anomaly_busy_trips=positive_int(env, "ANOMALY_BUSY_TRIPS", 4),
            llm_url=env.get("LLM_URL") or None,
            llm_model=env.get("LLM_MODEL") or "qwen2.5:3b",
            llm_timeout_seconds=positive_int(env, "LLM_TIMEOUT_SECONDS", 120),
            llm_max_steps=positive_int(env, "LLM_MAX_STEPS", 6),
            hosted_llm_url=env.get("HOSTED_LLM_URL") or DEFAULT_HOSTED_URL,
            hosted_llm_model=env.get("HOSTED_LLM_MODEL") or None,
            hosted_llm_api_key=env.get("HOSTED_LLM_API_KEY") or None,
            llm_order=order,
            anomaly_candidates=positive_int(env, "ANOMALY_CANDIDATES", 30),
            anomaly_claim_ttl_seconds=positive_int(env, "ANOMALY_CLAIM_TTL_SECONDS", 600),
            compare_models=tuple(
                m.strip() for m in env.get("HOSTED_LLM_COMPARE_MODELS", "").split(",") if m.strip()
            ),
            compare_suspects=positive_int(env, "COMPARE_SUSPECTS", 10),
        )
