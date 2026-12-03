"""Wiring for a dispatch agent."""

import logging
import os
import signal
import threading
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from bixi_common.adapters.cassandra_connection import CassandraConnection
from bixi_common.adapters.cassandra_lease_store import CassandraLeaseStore
from bixi_common.adapters.cassandra_node_registry import CassandraNodeRegistry
from bixi_common.adapters.jsonl_request_log import JsonlRequestLog
from bixi_common.adapters.logged_reader import LoggedReader
from bixi_common.domain.role_settings import RoleSettings
from bixi_common.services.role_runner import RoleRunner

from bixi_dispatch_agents.adapters.cassandra_ai_metrics_store import CassandraAiMetricsStore
from bixi_dispatch_agents.adapters.cassandra_anomaly_store import CassandraAnomalyStore
from bixi_dispatch_agents.adapters.cassandra_plan_sink import CassandraPlanSink
from bixi_dispatch_agents.adapters.cassandra_replay_source import CassandraReplaySource
from bixi_dispatch_agents.adapters.cassandra_review_sink import CassandraReviewSink
from bixi_dispatch_agents.adapters.cassandra_tender_store import CassandraTenderStore
from bixi_dispatch_agents.adapters.cassandra_zone_source import CassandraZoneSource
from bixi_dispatch_agents.adapters.memory_tender_store import MemoryTenderStore
from bixi_dispatch_agents.adapters.ollama_chat_model import OllamaChatModel
from bixi_dispatch_agents.adapters.openai_chat_model import OpenAiChatModel
from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.model_comparison_report import ModelComparisonReport
from bixi_dispatch_agents.domain.model_offer import HOSTED, OPENAI_API, ModelOffer
from bixi_dispatch_agents.domain.replay_clock import ReplayClock
from bixi_dispatch_agents.domain.replay_report import ReplayReport
from bixi_dispatch_agents.domain.zone_map import ZoneMap
from bixi_dispatch_agents.ports.chat_model import ChatModel
from bixi_dispatch_agents.ports.dispatch_policy import DispatchPolicy
from bixi_dispatch_agents.replay_settings import ReplaySettings
from bixi_dispatch_agents.services.agent_policy import AgentPolicy
from bixi_dispatch_agents.services.ai_budget import AiBudget
from bixi_dispatch_agents.services.ai_metrics import AiMetrics
from bixi_dispatch_agents.services.ai_metrics_publisher import AiMetricsPublisher
from bixi_dispatch_agents.services.ai_queue import AiQueue
from bixi_dispatch_agents.services.anomaly_agent import AnomalyAgent
from bixi_dispatch_agents.services.anomaly_investigator import AnomalyInvestigator
from bixi_dispatch_agents.services.asker_trade_advisor import AskerTradeAdvisor
from bixi_dispatch_agents.services.contract_net import ContractNet
from bixi_dispatch_agents.services.greedy_policy import GreedyPolicy
from bixi_dispatch_agents.services.guarded_chat_model import GuardedChatModel
from bixi_dispatch_agents.services.lease_manager import LeaseManager
from bixi_dispatch_agents.services.model_announcer import ModelAnnouncer
from bixi_dispatch_agents.services.model_asker import ModelAsker
from bixi_dispatch_agents.services.model_comparison import ModelComparison
from bixi_dispatch_agents.services.move_planner import MovePlanner
from bixi_dispatch_agents.services.no_dispatch_policy import NoDispatchPolicy
from bixi_dispatch_agents.services.plan_reviewer import PlanReviewer
from bixi_dispatch_agents.services.replay_simulator import ReplaySimulator
from bixi_dispatch_agents.services.suspect_claims import SuspectClaims
from bixi_dispatch_agents.services.suspect_finder import SuspectFinder
from bixi_dispatch_agents.services.trade_awards import TradeAwards
from bixi_dispatch_agents.services.zone_agent import ZoneAgent
from bixi_dispatch_agents.settings import AgentSettings

logger = logging.getLogger(__name__)

STOP_WAIT_SECONDS = 3
REPLAY_TOKENS_PER_MINUTE = 10**9


def _client(
    offer: ModelOffer, settings: AgentSettings, guard: GuardedChatModel | None = None
) -> ChatModel:
    """Build the client for a model offer.

    Args:
        offer: The model and the API it is reached with.
        settings: The timeout, and the hosted key, which only the hosted offer uses.
        guard: This agent's guarded hosted model, which a hosted offer goes through so its
            calls count in the AI metrics and budget, or None.

    Returns:
        The client.
    """
    if offer.api == OPENAI_API:
        key = settings.hosted_llm_api_key if offer.kind == HOSTED else None
        client = OpenAiChatModel(offer.url, offer.model, key, settings.llm_timeout_seconds)
        if offer.kind == HOSTED and guard is not None:
            return GuardedChatModel(
                client,
                guard.budget,
                guard.metrics,
                "anomaly",
                offer.label,
                settings.ai_price_in_per_m,
                settings.ai_price_out_per_m,
            )
        return client
    return OllamaChatModel(offer.url, offer.model, settings.llm_timeout_seconds)


def _guarded_model(
    settings: AgentSettings, budget: AiBudget, metrics: AiMetrics
) -> GuardedChatModel | None:
    """Build this agent's hosted model behind the AI guardrails.

    Args:
        settings: The hosted model, its key, its timeout and its prices.
        budget: This agent's limits.
        metrics: This agent's counters.

    Returns:
        The guarded model, with the short per-call timeout for reviews and trades, or None
        if no key is set.
    """
    offer = _hosted_offer(settings)
    if offer is None:
        return None
    client = OpenAiChatModel(
        offer.url, offer.model, settings.hosted_llm_api_key, settings.ai_timeout_seconds
    )
    return GuardedChatModel(
        client,
        budget,
        metrics,
        "ask",
        offer.label,
        settings.ai_price_in_per_m,
        settings.ai_price_out_per_m,
    )


def _plan_reviewer(
    settings: AgentSettings,
    asker: ModelAsker,
    session: Any,
    reader: LoggedReader,
    report: AgentRunReport,
) -> PlanReviewer | None:
    """Build the model review of each zone's plan, if it can run.

    Args:
        settings: Whether plan reviews are on.
        asker: The shared model client.
        session: An open session.
        reader: Sends and logs each write.
        report: Counts the reviews.

    Returns:
        The reviewer, or None when reviews are off, no hosted model is set, or the plan table
        has no review columns yet.
    """
    if not settings.plan_review or not asker.enabled:
        return None
    try:
        sink = CassandraReviewSink(session, reader)
    # A keyspace created before plan reviews has no review columns until they are added.
    except Exception as error:
        logger.warning("Plan reviews are off, since dispatch_plans cannot take them: %s", error)
        return None
    return PlanReviewer(asker, sink, report)


def _hosted_offer(settings: AgentSettings) -> ModelOffer | None:
    """Describe this node's hosted model, if one is set.

    Args:
        settings: The hosted model's URL and name.

    Returns:
        The offer, or None if no hosted model or no key is set.
    """
    if settings.hosted_llm_model is None or settings.hosted_llm_api_key is None:
        return None
    host = urlparse(settings.hosted_llm_url).hostname or settings.hosted_llm_url
    return ModelOffer(HOSTED, host, OPENAI_API, settings.hosted_llm_url, settings.hosted_llm_model)


def main() -> None:
    """Plan the zones this agent leases until stopped, then write the run report."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = AgentSettings.from_env(os.environ)
    request_log = JsonlRequestLog(
        settings.results_dir / f"dispatch-agent-{settings.agent_id}.jsonl"
    )
    connection = CassandraConnection(settings.cassandra)
    session = connection.open()
    reader = LoggedReader(session, request_log, settings.read_concurrency)
    zone_map = ZoneMap()
    lease_store = CassandraLeaseStore(session, reader)
    leases = LeaseManager(
        lease_store,
        settings.agent_id,
        zone_map.zone_names,
        settings.lease_ttl_seconds,
    )
    planner = MovePlanner(
        settings.truck_capacity,
        settings.trucks_per_zone,
        settings.risk_threshold,
        settings.max_move_m,
    )
    report = AgentRunReport(settings.agent_id, settings.deployment, datetime.now(UTC))
    stop = threading.Event()
    # The shared AI client: guardrails, metrics and a queue that keeps the model off the
    # planning path. The solver's plan is always written first, and reviews and trades run
    # as queued jobs through asker, falling back to the rules when it returns None.
    hosted = _hosted_offer(settings)
    metrics = AiMetrics(settings.agent_id, None if hosted is None else hosted.label)
    budget = AiBudget(
        settings.ai_tokens_per_minute,
        settings.ai_cost_cap_usd,
        settings.ai_cluster_cost_cap_usd,
        settings.ai_failures_to_trip,
        settings.ai_cooldown_seconds,
    )
    guard = _guarded_model(settings, budget, metrics)
    asker = ModelAsker(guard, metrics)
    ai_queue = AiQueue(metrics, settings.ai_workers, settings.ai_queue_size)
    ai_queue.start(stop)
    AiMetricsPublisher(
        settings.agent_id,
        CassandraAiMetricsStore(session, reader),
        metrics,
        budget,
        settings.ai_metrics_seconds,
    ).start(stop)
    logger.info("AI reviews and trades use %s", asker.label or "the rules only (no key set)")
    contract_net = ContractNet(
        CassandraTenderStore(session, reader, settings.tender_ttl_seconds),
        report,
        settings.truck_capacity,
        settings.max_move_m,
        settings.calls_per_zone,
        settings.cycle_seconds,
        settings.tender_ttl_seconds,
        # Without a model the nearest bid wins at once, with no cycle spent waiting.
        awards=TradeAwards(
            AskerTradeAdvisor(asker),
            ai_queue,
            timedelta(seconds=settings.ai_timeout_seconds + settings.cycle_seconds),
        )
        if asker.enabled
        else None,
    )
    zone_source = CassandraZoneSource(session, reader)
    agent = ZoneAgent(
        zone_source,
        leases,
        planner,
        CassandraPlanSink(session, reader),
        contract_net,
        zone_map,
        report,
        settings.cycle_seconds,
        settings.forecast_hour,
        reviewer=_plan_reviewer(settings, asker, session, reader, report),
        queue=ai_queue,
    )
    roles = RoleSettings.from_env(os.environ)
    registry = CassandraNodeRegistry(session, reader)
    node_id = roles.node_id or settings.agent_id
    # On a cluster node the agent announces itself, so the node registry lists it.
    if roles.node_id is not None:
        RoleRunner(
            "dispatch-agent",
            roles.node_id,
            registry,
            roles.interval_seconds,
            roles.ttl_seconds,
        ).start(stop)
    # Every agent investigates anomalies, each taking its share of the suspects by lease.
    anomaly_active = threading.Event()
    anomaly_active.set()
    anomaly = AnomalyAgent(
        CassandraAnomalyStore(session, reader),
        zone_source,
        registry,
        SuspectFinder(
            settings.anomaly_stuck_hours,
            settings.anomaly_quiet_hours,
            settings.anomaly_busy_trips,
            settings.anomaly_candidates,
        ),
        AnomalyInvestigator(settings.llm_max_steps),
        lambda offer: _client(offer, settings, guard),
        report,
        anomaly_active,
        node_id,
        settings.anomaly_cycle_seconds,
        settings.forecast_hour,
        hosted=hosted,
        order=settings.llm_order,
        claims=SuspectClaims(lease_store, settings.agent_id, settings.anomaly_claim_ttl_seconds),
        claims_per_cycle=settings.anomaly_max_suspects,
    )
    anomaly_thread = threading.Thread(target=anomaly.run, args=(stop,), name="anomaly", daemon=True)
    anomaly_thread.start()
    # A node running the model profile offers its model to every agent while it is ready.
    if settings.llm_url is not None:
        local_model = OllamaChatModel(
            settings.llm_url, settings.llm_model, settings.llm_timeout_seconds
        )
        ModelAnnouncer(
            registry,
            node_id,
            settings.llm_url,
            settings.llm_model,
            local_model.available,
            roles.interval_seconds,
            roles.ttl_seconds,
        ).start(stop)

    def shut_down(_signum: int, _frame: object) -> None:
        """Stop after the current cycle when Docker stops the container.

        Args:
            _signum: The signal received.
            _frame: The interrupted frame.
        """
        stop.set()

    signal.signal(signal.SIGTERM, shut_down)
    signal.signal(signal.SIGINT, shut_down)
    logger.info(
        "Agent %s planning every %d s with %d s leases (%s), forecast hour %s",
        settings.agent_id,
        settings.cycle_seconds,
        settings.lease_ttl_seconds,
        settings.deployment,
        settings.forecast_hour or "current",
    )
    try:
        agent.run(stop)
    finally:
        stop.set()
        # Docker kills the container 10 s after asking it to stop, so an investigation still
        # waiting on the model is abandoned rather than allowed to lose the run report.
        anomaly_thread.join(STOP_WAIT_SECONDS)
        leases.release_all()
        path = report.write(settings.results_dir, datetime.now(UTC))
        logger.info("Wrote the run report to %s", path)
        connection.close()
        request_log.close()


def compare_models() -> None:
    """Ask each model in HOSTED_LLM_COMPARE_MODELS about the same suspects, and report.

    Raises:
        SystemExit: If no models to compare, or no key, are set.
    """
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = AgentSettings.from_env(os.environ)
    if not settings.compare_models or settings.hosted_llm_api_key is None:
        raise SystemExit("Set HOSTED_LLM_COMPARE_MODELS and HOSTED_LLM_API_KEY in .env")
    request_log = JsonlRequestLog(settings.results_dir / "model-compare.jsonl")
    connection = CassandraConnection(settings.cassandra)
    session = connection.open()
    try:
        reader = LoggedReader(session, request_log, settings.read_concurrency)
        never_active = threading.Event()
        # The agent is used only to sense, with no model offers, so it never investigates.
        agent = AnomalyAgent(
            CassandraAnomalyStore(session, reader),
            CassandraZoneSource(session, reader),
            CassandraNodeRegistry(session, reader),
            SuspectFinder(
                settings.anomaly_stuck_hours,
                settings.anomaly_quiet_hours,
                settings.anomaly_busy_trips,
                settings.compare_suspects,
            ),
            AnomalyInvestigator(settings.llm_max_steps),
            lambda offer: _client(offer, settings),
            AgentRunReport("compare", settings.deployment, datetime.now(UTC)),
            never_active,
            "compare",
            settings.anomaly_cycle_seconds,
            settings.forecast_hour,
        )
        sensed = agent.sense(skip_done=False)
        if sensed is None or not sensed.suspects:
            raise SystemExit("No suspects found, so there is nothing to compare on")
        logger.info(
            "Comparing %d models on %d suspects",
            len(settings.compare_models),
            len(sensed.suspects),
        )
        models = [
            (
                model,
                OpenAiChatModel(
                    settings.hosted_llm_url,
                    model,
                    settings.hosted_llm_api_key,
                    settings.llm_timeout_seconds,
                ),
            )
            for model in settings.compare_models
        ]
        results = ModelComparison(AnomalyInvestigator(settings.llm_max_steps), models).run(
            sensed, settings.compare_suspects
        )
    finally:
        connection.close()
        request_log.close()
    report = ModelComparisonReport(
        deployment=settings.deployment,
        generated_at=datetime.now(UTC),
        level=sensed.level,
        suspects=sensed.suspects[: settings.compare_suspects],
        results=results,
    )
    logger.info("Wrote %s", report.write(settings.results_dir))


def _replay_asker() -> ModelAsker:
    """Build the shared model client for a replay, from the same settings as an agent.

    Returns:
        The client, behind the same guardrails as a live agent.

    Raises:
        SystemExit: If no hosted model or key is set.
    """
    settings = AgentSettings.from_env(os.environ)
    hosted = _hosted_offer(settings)
    if hosted is None:
        raise SystemExit("Set HOSTED_LLM_MODEL and HOSTED_LLM_API_KEY in .env for a plan review")
    metrics = AiMetrics("replay", hosted.label)
    # A replay asks as fast as the model answers, so only the daily cost caps limit it.
    budget = AiBudget(
        REPLAY_TOKENS_PER_MINUTE,
        settings.ai_cost_cap_usd,
        settings.ai_cluster_cost_cap_usd,
        settings.ai_failures_to_trip,
        settings.ai_cooldown_seconds,
    )
    return ModelAsker(_guarded_model(settings, budget, metrics), metrics)


def replay_score() -> None:
    """Replay a window of real trips under each dispatch policy and write the scores."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = ReplaySettings.from_env(os.environ)
    request_log = JsonlRequestLog(settings.results_dir / "replay-score.jsonl")
    connection = CassandraConnection(settings.cassandra)
    session = connection.open()
    try:
        reader = LoggedReader(session, request_log, settings.read_concurrency)
        replay = CassandraReplaySource(session, reader).read(
            settings.start_at, settings.end_at, settings.state_at
        )
    finally:
        connection.close()
        request_log.close()
    logger.info(
        "Replaying %d stations, %d from the snapshot, with %d trip events",
        len(replay.stations),
        len(replay.from_snapshot),
        len(replay.events),
    )
    zones = ZoneMap().assign(replay.stations)
    zone_of = {s.station_id: zone for zone, stations in zones.items() for s in stations}
    simulator = ReplaySimulator(
        zone_of,
        settings.trucks_per_zone,
        settings.cycle_minutes,
        settings.handling_minutes,
        settings.truck_speed_kmh,
    )
    # Each agent policy gets its own contract net, on the replay's clock with calls open for
    # one cycle, so one policy's tenders never reach the next.
    cycle_seconds = settings.cycle_minutes * 60

    def agent_policy(reviewer: PlanReviewer | None) -> AgentPolicy:
        """Build the agents' policy, with or without the model's review.

        Args:
            reviewer: Reviews each zone's own moves, or None for the solver alone.

        Returns:
            The policy.
        """
        clock = ReplayClock(settings.start_at)
        contract_net = ContractNet(
            MemoryTenderStore(clock),
            AgentRunReport("replay", settings.deployment, settings.start_at),
            settings.truck_capacity,
            settings.max_move_m,
            settings.calls_per_zone,
            bid_window_seconds=cycle_seconds,
            tender_ttl_seconds=3 * cycle_seconds,
        )
        return AgentPolicy(
            zones,
            replay.forecasts,
            contract_net,
            clock,
            settings.truck_capacity,
            settings.risk_threshold,
            settings.max_move_m,
            reviewer=reviewer,
        )

    policies: list[DispatchPolicy] = [
        NoDispatchPolicy(),
        GreedyPolicy(zones, settings.truck_capacity, settings.risk_threshold, settings.max_move_m),
        agent_policy(None),
    ]
    review_report = None
    if settings.plan_review:
        review_report = AgentRunReport("replay-review", settings.deployment, settings.start_at)
        policies.append(agent_policy(PlanReviewer(_replay_asker(), report=review_report)))
    results = []
    for policy in policies:
        result = simulator.run(replay, policy)
        logger.info(
            "%s: %d empty and %d full station-minutes, %d bikes moved",
            result.policy,
            result.empty_minutes,
            result.full_minutes,
            result.bikes_moved,
        )
        results.append(result)
    report = ReplayReport(
        deployment=settings.deployment,
        generated_at=datetime.now(UTC),
        window_start=settings.start_at,
        window_end=settings.end_at,
        state_at=settings.state_at,
        settings={
            "cycle_minutes": settings.cycle_minutes,
            "handling_minutes": settings.handling_minutes,
            "truck_speed_kmh": settings.truck_speed_kmh,
            "truck_capacity": settings.truck_capacity,
            "trucks_per_zone": settings.trucks_per_zone,
            "zones": len(zones),
            "risk_threshold": settings.risk_threshold,
            "max_move_m": settings.max_move_m,
            "calls_per_zone": settings.calls_per_zone,
        },
        stations=len(replay.stations),
        from_snapshot=len(replay.from_snapshot),
        events=len(replay.events),
        skipped_events=replay.skipped_events,
        forecast_sources=replay.forecast_sources,
        results=results,
        plan_review=None
        if review_report is None
        else review_report.to_dict(datetime.now(UTC))["plan_review"],
    )
    logger.info("Wrote %s", report.write(settings.results_dir))


if __name__ == "__main__":
    main()
