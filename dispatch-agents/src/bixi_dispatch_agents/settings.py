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
# Chosen by the model comparison in results/task-5/model-compare-20261201T141503Z.json.
DEFAULT_HOSTED_MODEL = "google/gemini-3.5-flash-lite"
# The hosted model is tried first, so a node with a key uses it even if a local model runs.
DEFAULT_ORDER = (HOSTED, LOCAL)
# Who may choose a truck loan between zones, or "off" for no loans.
TRUCK_LOAN_MODES = ("off", "rules", "model")
# Who sets how much of each spare station a zone offers in its bids, or "off" for all of it.
BID_ADVICE_MODES = ("off", "rules", "model")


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
        hosted_llm_model: Name of the hosted model. It is used only when a key is set.
        hosted_llm_api_key: Key for the hosted API, kept out of the settings' text form.
        llm_order: Kinds of model to try, in order, from "local" and "hosted".
        compare_models: Hosted models the comparison command runs side by side.
        compare_suspects: Most suspects each model is asked about in a comparison.
        ai_timeout_seconds: Longest wait for one reply to a plan review or trade question.
        ai_tokens_per_minute: Most tokens this agent may use in any 60 seconds.
        ai_cost_cap_usd: Most this agent may spend on the model per Montreal day.
        ai_cluster_cost_cap_usd: Most every agent together may spend per Montreal day.
        ai_failures_to_trip: Model failures in a row after which the rules decide alone.
        ai_cooldown_seconds: How long the rules decide alone before the model is tried again.
        ai_price_in_per_m: US dollars per million prompt tokens, used only when the provider
            reports no cost.
        ai_price_out_per_m: US dollars per million completion tokens, likewise.
        ai_workers: Model jobs run at once, off the planning path.
        ai_queue_size: Model jobs waiting at most, beyond which new ones are dropped.
        ai_metrics_seconds: Time between writes of this agent's AI metrics.
        plan_review: Whether a model reviews each zone's stored plan, when a hosted model
            is set.
        moves_per_truck: Moves one truck may chain in a cycle, through the router shared
            with the replay, 3 by default. 1 keeps single trips.
        route_max_minutes: Longest a chained route may take.
        handling_minutes: Minutes to load and unload one move, for timing routes.
        truck_speed_kmh: Average driving speed, for timing routes.
        zone_alerts: Whether known events and demand surges let the model set how early a
            zone acts. On by default.
        surge_bikes: Bikes a station must be off the forecast over one surge window to count.
        surge_stations: Stations that must be that far off for a demand surge.
        surge_minutes: Minutes over which bikes are compared with the forecast, whatever the
            cycle.
        truck_loans: Whether a zone with stations left unserved may borrow a truck from
            another zone for the hour: "model" (the default) to let the model choose, with the
            rules as its fallback and alone when no model is set, "rules" to choose the lender
            by rule, or "off".
        loan_min_gap: Fewest more stations left short a borrower must have than a lender that
            has some of its own left short.
        bid_advice: Who sets how much of each spare station a zone offers other zones:
            "model" (the default) to let the model decide, with the hold-back rule as its
            fallback and alone when no model is set, "rules" for the hold-back rule, or "off"
            to offer every spare bike.
        bid_hold_back_percent: Share of each spare the hold-back rule keeps back.
        bid_advice_minutes: Shortest time between two model questions about one zone's offers.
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
    hosted_llm_model: str | None = DEFAULT_HOSTED_MODEL
    hosted_llm_api_key: str | None = field(default=None, repr=False)
    llm_order: tuple[str, ...] = DEFAULT_ORDER
    anomaly_candidates: int = 30
    anomaly_claim_ttl_seconds: int = 600
    compare_models: tuple[str, ...] = ()
    compare_suspects: int = 10
    ai_timeout_seconds: int = 15
    ai_tokens_per_minute: int = 60000
    ai_cost_cap_usd: float = 1.0
    ai_cluster_cost_cap_usd: float = 3.0
    ai_failures_to_trip: int = 3
    ai_cooldown_seconds: int = 120
    ai_price_in_per_m: float = 0.10
    ai_price_out_per_m: float = 0.40
    ai_workers: int = 2
    ai_queue_size: int = 32
    ai_metrics_seconds: int = 10
    plan_review: bool = True
    moves_per_truck: int = 3
    route_max_minutes: int = 60
    handling_minutes: int = 10
    truck_speed_kmh: int = 20
    zone_alerts: bool = True
    surge_bikes: int = 5
    surge_stations: int = 3
    surge_minutes: int = 10
    truck_loans: str = "model"
    loan_min_gap: int = 3
    bid_advice: str = "model"
    bid_hold_back_percent: int = 50
    bid_advice_minutes: int = 10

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
            hosted_llm_model=env.get("HOSTED_LLM_MODEL") or DEFAULT_HOSTED_MODEL,
            hosted_llm_api_key=env.get("HOSTED_LLM_API_KEY") or None,
            llm_order=order,
            anomaly_candidates=positive_int(env, "ANOMALY_CANDIDATES", 30),
            anomaly_claim_ttl_seconds=positive_int(env, "ANOMALY_CLAIM_TTL_SECONDS", 600),
            compare_models=tuple(
                m.strip() for m in env.get("HOSTED_LLM_COMPARE_MODELS", "").split(",") if m.strip()
            ),
            compare_suspects=positive_int(env, "COMPARE_SUSPECTS", 10),
            ai_timeout_seconds=positive_int(env, "AI_TIMEOUT_SECONDS", 15),
            ai_tokens_per_minute=positive_int(env, "AI_TOKENS_PER_MINUTE", 60000),
            ai_cost_cap_usd=_positive_float(env, "AI_COST_CAP_USD", 1.0),
            ai_cluster_cost_cap_usd=_positive_float(env, "AI_CLUSTER_COST_CAP_USD", 3.0),
            ai_failures_to_trip=positive_int(env, "AI_FAILURES_TO_TRIP", 3),
            ai_cooldown_seconds=positive_int(env, "AI_COOLDOWN_SECONDS", 120),
            ai_price_in_per_m=_positive_float(env, "AI_PRICE_IN_PER_M", 0.10),
            ai_price_out_per_m=_positive_float(env, "AI_PRICE_OUT_PER_M", 0.40),
            ai_workers=positive_int(env, "AI_WORKERS", 2),
            ai_queue_size=positive_int(env, "AI_QUEUE_SIZE", 32),
            ai_metrics_seconds=positive_int(env, "AI_METRICS_SECONDS", 10),
            plan_review=env.get("PLAN_REVIEW", "true").strip().lower() not in ("0", "false", "no"),
            moves_per_truck=positive_int(env, "AGENT_MOVES_PER_TRUCK", 3),
            route_max_minutes=positive_int(env, "AGENT_ROUTE_MAX_MINUTES", 60),
            handling_minutes=positive_int(env, "AGENT_HANDLING_MINUTES", 10),
            truck_speed_kmh=positive_int(env, "AGENT_TRUCK_SPEED_KMH", 20),
            zone_alerts=env.get("AGENT_ZONE_ALERTS", "true").strip().lower()
            not in ("0", "false", "no"),
            surge_bikes=positive_int(env, "AGENT_SURGE_BIKES", 5),
            surge_stations=positive_int(env, "AGENT_SURGE_STATIONS", 3),
            surge_minutes=positive_int(env, "AGENT_SURGE_MINUTES", 10),
            truck_loans=_truck_loans(env),
            loan_min_gap=positive_int(env, "AGENT_LOAN_MIN_GAP", 3),
            bid_advice=_bid_advice(env),
            bid_hold_back_percent=percent(env, "AGENT_BID_HOLD_BACK_PERCENT", 50),
            bid_advice_minutes=positive_int(env, "AGENT_BID_ADVICE_MINUTES", 10),
        )


def _positive_float(env: Mapping[str, str], name: str, default: float) -> float:
    """Read a positive number from the environment.

    Args:
        env: Environment variables to read from.
        name: Name of the variable.
        default: Value to use when the variable is not set.

    Returns:
        The parsed value.

    Raises:
        ValueError: If the value is not a positive number.
    """
    raw = env.get(name) or str(default)
    try:
        value = float(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be a number, got {raw!r}") from error
    if not value > 0:
        raise ValueError(f"{name} must be positive, got {value}")
    return value


def _truck_loans(env: Mapping[str, str]) -> str:
    """Read AGENT_TRUCK_LOANS.

    Args:
        env: Environment variables to read from.

    Returns:
        "off", "rules" or "model".

    Raises:
        ValueError: If the value is not one of those.
    """
    value = env.get("AGENT_TRUCK_LOANS", "model").strip().lower() or "model"
    if value not in TRUCK_LOAN_MODES:
        raise ValueError(f"AGENT_TRUCK_LOANS must be one of {', '.join(TRUCK_LOAN_MODES)}")
    return value


def _bid_advice(env: Mapping[str, str]) -> str:
    """Read AGENT_BID_ADVICE.

    Args:
        env: Environment variables to read from.

    Returns:
        "off", "rules" or "model".

    Raises:
        ValueError: If the value is not one of those.
    """
    value = env.get("AGENT_BID_ADVICE", "model").strip().lower() or "model"
    if value not in BID_ADVICE_MODES:
        raise ValueError(f"AGENT_BID_ADVICE must be one of {', '.join(BID_ADVICE_MODES)}")
    return value


def percent(env: Mapping[str, str], name: str, default: int) -> int:
    """Read a whole percentage from 0 to 100.

    Args:
        env: Environment variables to read from.
        name: Name of the variable.
        default: Value to use when the variable is not set.

    Returns:
        The parsed value.

    Raises:
        ValueError: If the value is not a whole number from 0 to 100.
    """
    raw = (env.get(name) or "").strip() or str(default)
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be a whole number, got {raw!r}") from error
    if not 0 <= value <= 100:
        raise ValueError(f"{name} must be from 0 to 100, got {value}")
    return value
