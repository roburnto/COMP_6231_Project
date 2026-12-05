"""Wiring for a dispatch agent."""

import json
import logging
import os
import signal
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from bixi_common.adapters.cassandra_connection import CassandraConnection
from bixi_common.adapters.cassandra_lease_store import CassandraLeaseStore
from bixi_common.adapters.cassandra_node_registry import CassandraNodeRegistry
from bixi_common.adapters.jsonl_request_log import JsonlRequestLog
from bixi_common.adapters.logged_reader import LoggedReader
from bixi_common.domain.role_settings import RoleSettings
from bixi_common.domain.station import Station
from bixi_common.services.role_runner import RoleRunner

from bixi_dispatch_agents.adapters.cassandra_ai_metrics_store import CassandraAiMetricsStore
from bixi_dispatch_agents.adapters.cassandra_anomaly_store import CassandraAnomalyStore
from bixi_dispatch_agents.adapters.cassandra_loan_store import CassandraLoanStore
from bixi_dispatch_agents.adapters.cassandra_outcome_source import CassandraOutcomeSource
from bixi_dispatch_agents.adapters.cassandra_plan_sink import CassandraPlanSink
from bixi_dispatch_agents.adapters.cassandra_replay_source import CassandraReplaySource
from bixi_dispatch_agents.adapters.cassandra_review_sink import CassandraReviewSink
from bixi_dispatch_agents.adapters.cassandra_tender_store import CassandraTenderStore
from bixi_dispatch_agents.adapters.cassandra_zone_source import CassandraZoneSource
from bixi_dispatch_agents.adapters.gtfs_metro_reader import GtfsMetroReader
from bixi_dispatch_agents.adapters.json_event_list import JsonEventList
from bixi_dispatch_agents.adapters.memory_loan_store import MemoryLoanStore
from bixi_dispatch_agents.adapters.memory_tender_store import MemoryTenderStore
from bixi_dispatch_agents.adapters.ollama_chat_model import OllamaChatModel
from bixi_dispatch_agents.adapters.openai_chat_model import OpenAiChatModel
from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.anomaly_judge_report import AnomalyJudgeReport
from bixi_dispatch_agents.domain.anomaly_report import AnomalyReport
from bixi_dispatch_agents.domain.model_choice import ModelChoice
from bixi_dispatch_agents.domain.model_comparison_report import ModelComparisonReport
from bixi_dispatch_agents.domain.model_offer import HOSTED, OPENAI_API, ModelOffer
from bixi_dispatch_agents.domain.replay_clock import ReplayClock
from bixi_dispatch_agents.domain.replay_input import ReplayInput
from bixi_dispatch_agents.domain.replay_report import ReplayReport
from bixi_dispatch_agents.domain.replay_summary import ReplaySummary
from bixi_dispatch_agents.domain.zone_anomaly import ZoneAnomaly
from bixi_dispatch_agents.domain.zone_map import ZoneMap
from bixi_dispatch_agents.judge_settings import JudgeSettings
from bixi_dispatch_agents.ports.chat_model import ChatModel
from bixi_dispatch_agents.ports.dispatch_policy import DispatchPolicy
from bixi_dispatch_agents.replay_settings import ReplaySettings
from bixi_dispatch_agents.services.agent_policy import AgentPolicy
from bixi_dispatch_agents.services.ai_budget import AiBudget, montreal_today
from bixi_dispatch_agents.services.ai_metrics import AiMetrics
from bixi_dispatch_agents.services.ai_metrics_publisher import AiMetricsPublisher
from bixi_dispatch_agents.services.ai_queue import AiQueue
from bixi_dispatch_agents.services.anomaly_agent import AnomalyAgent
from bixi_dispatch_agents.services.anomaly_investigator import AnomalyInvestigator
from bixi_dispatch_agents.services.anomaly_judge import AnomalyJudge
from bixi_dispatch_agents.services.asker_bid_advisor import AskerBidAdvisor
from bixi_dispatch_agents.services.asker_loan_advisor import AskerLoanAdvisor
from bixi_dispatch_agents.services.asker_trade_advisor import AskerTradeAdvisor
from bixi_dispatch_agents.services.bid_limits import BidLimits
from bixi_dispatch_agents.services.central_policy import CentralPolicy
from bixi_dispatch_agents.services.contract_net import ContractNet
from bixi_dispatch_agents.services.greedy_policy import GreedyPolicy
from bixi_dispatch_agents.services.guarded_chat_model import GuardedChatModel
from bixi_dispatch_agents.services.inline_queue import InlineQueue
from bixi_dispatch_agents.services.lease_manager import LeaseManager
from bixi_dispatch_agents.services.model_announcer import ModelAnnouncer
from bixi_dispatch_agents.services.model_asker import ModelAsker
from bixi_dispatch_agents.services.model_comparison import ModelComparison
from bixi_dispatch_agents.services.move_planner import MovePlanner
from bixi_dispatch_agents.services.no_dispatch_policy import NoDispatchPolicy
from bixi_dispatch_agents.services.plan_reviewer import PlanReviewer
from bixi_dispatch_agents.services.priority_policy import PriorityPolicy
from bixi_dispatch_agents.services.replay_simulator import ReplaySimulator
from bixi_dispatch_agents.services.suspect_claims import SuspectClaims
from bixi_dispatch_agents.services.suspect_finder import SuspectFinder
from bixi_dispatch_agents.services.trade_awards import TradeAwards
from bixi_dispatch_agents.services.truck_loans import TruckLoans
from bixi_dispatch_agents.services.truck_router import TruckRouter
from bixi_dispatch_agents.services.zone_agent import ZoneAgent
from bixi_dispatch_agents.services.zone_alerts import ZoneAlerts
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


def _zone_alerts(
    settings: AgentSettings, asker: ModelAsker, queue: AiQueue, store: CassandraAnomalyStore
) -> ZoneAlerts | None:
    """Build the zone anomaly check, which records each anomaly the model was asked about.

    Args:
        settings: The agent's settings.
        asker: The shared model client.
        queue: Runs the model call off the planning loop.
        store: Where anomalies are stored, beside broken stations.

    Returns:
        The check, or None when AGENT_ZONE_ALERTS is off.
    """
    if not settings.zone_alerts:
        return None

    def record(anomaly: ZoneAnomaly, choice: ModelChoice | None) -> None:
        """Store the anomaly with the model's level and reason, or as seen by the rules."""
        reason = (
            anomaly.detail
            if choice is None
            else (f"{anomaly.detail}. Level {choice.option_id}: {choice.reason}")
        )
        report = AnomalyReport(
            f"zone:{anomaly.zone}",
            anomaly.kind,
            reason,
            choice is not None,
            datetime.now(UTC),
            None if choice is None else choice.model,
        )
        if not store.write(report, "QUORUM"):
            logger.warning("Could not store the %s anomaly of %s", anomaly.kind, anomaly.zone)

    return ZoneAlerts(
        JsonEventList.load(),
        asker if asker.enabled else None,
        queue,
        settings.risk_threshold,
        settings.surge_bikes,
        settings.surge_stations,
        timedelta(minutes=settings.surge_minutes),
        timedelta(minutes=settings.route_max_minutes),
        on_decided=record,
    )


def _bid_limits(settings: AgentSettings, asker: ModelAsker, queue: AiQueue) -> BidLimits | None:
    """Build the limits on how much of each spare station a zone offers, per AGENT_BID_ADVICE.

    Args:
        settings: The agent's settings.
        asker: The shared model client.
        queue: Runs each question off the planning loop.

    Returns:
        The limits, or None when AGENT_BID_ADVICE is off, so every spare bike is offered.
    """
    if settings.bid_advice == "off":
        return None
    advisor = AskerBidAdvisor(asker) if settings.bid_advice == "model" and asker.enabled else None
    return BidLimits(
        queue,
        settings.bid_hold_back_percent,
        timedelta(minutes=settings.bid_advice_minutes),
        advisor,
        JsonEventList.load(),
    )


def _truck_loans(
    settings: AgentSettings,
    asker: ModelAsker,
    queue: AiQueue,
    session: Any,
    reader: LoggedReader,
) -> TruckLoans | None:
    """Build truck loans between zones, when AGENT_TRUCK_LOANS turns them on.

    Args:
        settings: The agent's settings.
        asker: The shared model client.
        queue: Runs each decision and claim off the planning loop.
        session: An open Cassandra session.
        reader: Sends and logs each request.

    Returns:
        The loans, or None when AGENT_TRUCK_LOANS is off. The agent sets each zone's centre
        once it has read the stations.
    """
    if settings.truck_loans == "off":
        return None
    advisor = AskerLoanAdvisor(asker) if settings.truck_loans == "model" and asker.enabled else None
    return TruckLoans(
        CassandraLoanStore(session, reader),
        settings.trucks_per_zone,
        queue,
        advisor,
        min_gap=settings.loan_min_gap,
    )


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
    # The planner may plan one move per truck trip, and the router chains them onto trucks.
    planner = MovePlanner(
        settings.truck_capacity,
        settings.trucks_per_zone * settings.moves_per_truck,
        settings.risk_threshold,
        settings.max_move_m,
    )
    router = TruckRouter(
        settings.truck_capacity,
        settings.moves_per_truck,
        settings.route_max_minutes,
        settings.handling_minutes,
        settings.truck_speed_kmh,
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
        limits=_bid_limits(settings, asker, ai_queue),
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
        router=router,
        trucks=settings.trucks_per_zone,
        alerts=_zone_alerts(settings, asker, ai_queue, CassandraAnomalyStore(session, reader)),
        loans=_truck_loans(settings, asker, ai_queue, session, reader),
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
    # The judge counts BIXI's flags from this time, before any model was asked.
    started_at = datetime.now(UTC)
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
        started_at=started_at,
        level=sensed.level,
        suspects=sensed.suspects[: settings.compare_suspects],
        results=results,
    )
    logger.info("Wrote %s", report.write(settings.results_dir))


def _replay_asker() -> tuple[ModelAsker, AiMetrics, AiBudget]:
    """Build the shared model client for a replay, from the same settings as an agent.

    Returns:
        The client, behind the same guardrails as a live agent, with its counters and
        budget, so the report can say what the calls cost and when the rules answered.

    Raises:
        SystemExit: If no hosted model or key is set.
    """
    settings = AgentSettings.from_env(os.environ)
    hosted = _hosted_offer(settings)
    if hosted is None:
        raise SystemExit(
            "Set HOSTED_LLM_MODEL and HOSTED_LLM_API_KEY in .env for a plan review, AI trades, "
            "zone alerts, truck loans or bid offers"
        )
    # A replay counts and caps the whole run as one day, so a run that crosses Montreal
    # midnight neither drops the calls made before it nor gets a second budget.
    run_day = montreal_today()
    metrics = AiMetrics("replay", hosted.label, today=lambda: run_day)
    # A replay asks as fast as the model answers, so only the cost caps limit it.
    budget = AiBudget(
        REPLAY_TOKENS_PER_MINUTE,
        settings.ai_cost_cap_usd,
        settings.ai_cluster_cost_cap_usd,
        settings.ai_failures_to_trip,
        settings.ai_cooldown_seconds,
        today=lambda: run_day,
    )
    return ModelAsker(_guarded_model(settings, budget, metrics), metrics), metrics, budget


def replay_score() -> None:
    """Replay one or more windows of real trips under each dispatch policy and score them.

    Each window writes its own report. A run of several days, or one using a model, also
    writes a summary with each policy's spread over the days, paired comparisons between
    policies and what the model calls cost.
    """
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = ReplaySettings.from_env(os.environ)
    metro = () if settings.metro_gtfs is None else GtfsMetroReader().read(settings.metro_gtfs)
    logger.info("BIXI-style priority uses %d metro stations", len(metro))
    # One model client for the whole run, so the cost cap covers every day replayed.
    asks = (
        settings.plan_review
        or settings.trade_advice
        or settings.zone_alerts
        or settings.loan_advice
        or settings.bid_advice
        or settings.live
    )
    ai = _replay_asker() if asks else None
    request_log = JsonlRequestLog(settings.results_dir / "replay-score.jsonl")
    connection = CassandraConnection(settings.cassandra)
    session = connection.open()
    reports: dict[str, list[ReplayReport]] = {}
    written: dict[str, list[str]] = {}
    excluded: dict[str, list[dict[str, Any]]] = {}
    try:
        reader = LoggedReader(session, request_log, settings.read_concurrency)
        source = CassandraReplaySource(session, reader)
        for group, start_at, end_at in settings.windows():
            replay = source.read(start_at, end_at, settings.state_at)
            # Every day must use the model's forecasts, so days compare like for like.
            if not settings.accepts(replay.forecast_sources):
                logger.warning(
                    "Skipping %s: %d station-hours have no model forecast, so run forecasting "
                    "for this day or set REPLAY_ALLOW_AVERAGE_FORECASTS",
                    start_at.isoformat(),
                    replay.forecast_sources.get("average", 0),
                )
                excluded.setdefault(group, []).append(
                    {
                        "window_start": start_at.isoformat(),
                        "forecast_sources": dict(replay.forecast_sources),
                        "reason": "station-hours without a model forecast",
                    }
                )
                continue
            report = replace(
                _replay_window(settings, replay, start_at, end_at, metro, ai), group=group
            )
            path = report.write(settings.results_dir)
            logger.info("Wrote %s", path)
            reports.setdefault(group, []).append(report)
            written.setdefault(group, []).append(path.name)
    finally:
        connection.close()
        request_log.close()
    if not reports:
        raise SystemExit("No day had model forecasts for every station-hour, so none was scored")
    # One summary per group of windows, since mornings and nights are not samples of one kind
    # of day. A summary also records what the model calls cost, so a run with a model always
    # gets one.
    for group, group_reports in reports.items():
        if len(group_reports) > 1 or ai is not None or group in excluded or group:
            summary = ReplaySummary(
                deployment=settings.deployment,
                generated_at=datetime.now(UTC),
                reports=group_reports,
                reports_written=written[group],
                ai=None if ai is None else _ai_usage(ai[1], ai[2]),
                excluded_days=excluded.get(group, []),
                group=group,
            )
            logger.info("Wrote %s", summary.write(settings.results_dir))
    for group in excluded.keys() - reports.keys():
        logger.warning("No day of group %r had model forecasts, so it has no summary", group)


def _ai_usage(metrics: AiMetrics, budget: AiBudget) -> dict[str, Any]:
    """Say what a replay's model calls cost, and how often the rules answered instead.

    Args:
        metrics: The replay client's counters, which cover the whole run, every group alike.
        budget: The replay client's budget.

    Returns:
        The counters, as the live agents publish them, with "scope" set to "run".
    """
    return {**metrics.snapshot(budget.breaker_open).to_dict(), "scope": "run"}


def _replay_window(
    settings: ReplaySettings,
    replay: ReplayInput,
    start_at: datetime,
    end_at: datetime,
    metro: tuple[Station, ...],
    ai: tuple[ModelAsker, AiMetrics, AiBudget] | None,
) -> ReplayReport:
    """Replay one window under every policy.

    Args:
        settings: The replay's settings.
        replay: The window's stations, start state, trips and forecasts.
        start_at: UTC start of the window.
        end_at: UTC end of the window.
        metro: Metro stations for the BIXI-style priority baseline.
        ai: The shared model client with its counters and budget, or None with no model.

    Returns:
        The window's report.
    """
    logger.info(
        "Replaying %s: %d stations, %d from the snapshot, with %d trip events",
        start_at.isoformat(),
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
        TruckRouter(
            settings.truck_capacity,
            settings.moves_per_truck,
            settings.route_max_minutes,
            settings.handling_minutes,
            settings.truck_speed_kmh,
        ),
        settings.truck_capacity,
    )
    # Each agent policy gets its own contract net, on the replay's clock with calls open for
    # one cycle, so one policy's tenders never reach the next.
    cycle_seconds = settings.cycle_minutes * 60

    def agent_policy(
        reviewer: PlanReviewer | None = None,
        report: AgentRunReport | None = None,
        awards: TradeAwards | None = None,
        alerts: ZoneAlerts | None = None,
        name: str | None = None,
        loans: TruckLoans | None = None,
        limits: BidLimits | None = None,
    ) -> AgentPolicy:
        """Build the agents' policy, with or without the model's review, trade picks or alerts.

        Args:
            reviewer: Reviews each zone's own moves, or None for the solver alone.
            report: Collects the contract-net counts, or None for a fresh one.
            awards: Lets the model pick each call's winner, or None for the nearest bid.
            alerts: Lets the model set how early a zone with an anomaly acts, or None.
            name: Name in the report, or None for the default.
            loans: Lets zones lend trucks for an hour, or None for no loans.
            limits: Sets how much of each spare station a zone offers, or None for all of it.

        Returns:
            The policy.
        """
        clock = ReplayClock(start_at)
        contract_net = ContractNet(
            MemoryTenderStore(clock),
            report or AgentRunReport("replay", settings.deployment, start_at),
            settings.truck_capacity,
            settings.max_move_m,
            settings.calls_per_zone,
            bid_window_seconds=cycle_seconds,
            tender_ttl_seconds=3 * cycle_seconds,
            awards=awards,
            limits=limits,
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
            name=name,
            alerts=alerts,
            loans=loans,
            moves_per_truck=settings.moves_per_truck,
            trucks_per_zone=settings.trucks_per_zone,
        )

    centres = TruckLoans.centres_of(zones)

    def truck_loans(advisor: AskerLoanAdvisor | None = None) -> TruckLoans:
        """Build a policy's own truck loans, in memory, decided at once.

        Args:
            advisor: Lets the model choose the lender, or None for the rules.

        Returns:
            The loans.
        """
        return TruckLoans(
            MemoryLoanStore(),
            settings.trucks_per_zone,
            InlineQueue(),
            advisor,
            centres,
            # A loan must be usable for at least one planning cycle.
            min_left=timedelta(minutes=settings.cycle_minutes),
            min_gap=settings.loan_min_gap,
        )

    def bid_limits(advisor: AskerBidAdvisor | None = None) -> BidLimits:
        """Build a policy's own limits on offers, decided at once, asked again each cycle.

        Args:
            advisor: Lets the model set the offers, or None for the hold-back rule.

        Returns:
            The limits.
        """
        return BidLimits(
            InlineQueue(),
            settings.bid_hold_back_percent,
            timedelta(minutes=settings.cycle_minutes),
            advisor,
            JsonEventList.load(),
        )

    every: list[DispatchPolicy] = [
        NoDispatchPolicy(),
        GreedyPolicy(zones, settings.truck_capacity, settings.risk_threshold, settings.max_move_m),
        PriorityPolicy(
            zones, metro, settings.truck_capacity, settings.risk_threshold, settings.max_move_m
        ),
        CentralPolicy(
            zones,
            replay.forecasts,
            settings.truck_capacity,
            settings.risk_threshold,
            settings.max_move_m,
        ),
        agent_policy(),
        agent_policy(loans=truck_loans(), name="agents-loans"),
        agent_policy(limits=bid_limits(), name="agents-holdback"),
    ]
    policies = [policy for policy in every if policy.name in settings.policies]
    review_report = trade_report = live_report = None
    if ai is not None and settings.plan_review:
        review_report = AgentRunReport("replay-review", settings.deployment, start_at)
        policies.append(agent_policy(PlanReviewer(ai[0], report=review_report)))
    if ai is not None and settings.trade_advice:
        trade_report = AgentRunReport("replay-trades", settings.deployment, start_at)
        # The replay runs each pick at once, so it compares the pick alone, without the
        # cycle a live call waits for the model.
        awards = TradeAwards(
            AskerTradeAdvisor(ai[0]), InlineQueue(), timedelta(seconds=cycle_seconds)
        )
        policies.append(agent_policy(report=trade_report, awards=awards, name="agents-ai-trades"))

    def zone_alerts(asker: ModelAsker) -> ZoneAlerts:
        """Build a policy's own zone anomalies, as live, with each answer used at once.

        Args:
            asker: The shared model client.

        Returns:
            The zone anomaly check.
        """
        return ZoneAlerts(
            JsonEventList.load(),
            asker,
            InlineQueue(),
            settings.risk_threshold,
            settings.surge_bikes,
            settings.surge_stations,
            timedelta(minutes=settings.surge_minutes),
            timedelta(minutes=settings.route_max_minutes),
        )

    alerts_of: dict[str, ZoneAlerts] = {}
    if ai is not None and settings.zone_alerts:
        alerts_of["agents-ai-orchestrated"] = zone_alerts(ai[0])
        policies.append(
            agent_policy(alerts=alerts_of["agents-ai-orchestrated"], name="agents-ai-orchestrated")
        )
    if ai is not None and settings.loan_advice:
        policies.append(
            agent_policy(loans=truck_loans(AskerLoanAdvisor(ai[0])), name="agents-ai-loans")
        )
    bid_report = None
    if ai is not None and settings.bid_advice:
        # Both use the model's winner picks, so the pair compares only who limits the offers.
        policies.append(
            agent_policy(
                awards=TradeAwards(
                    AskerTradeAdvisor(ai[0]), InlineQueue(), timedelta(seconds=cycle_seconds)
                ),
                limits=bid_limits(),
                name="agents-ai-trades-holdback",
            )
        )
        bid_report = AgentRunReport("replay-bids", settings.deployment, start_at)
        policies.append(
            agent_policy(
                report=bid_report,
                awards=TradeAwards(
                    AskerTradeAdvisor(ai[0]), InlineQueue(), timedelta(seconds=cycle_seconds)
                ),
                limits=bid_limits(AskerBidAdvisor(ai[0])),
                name="agents-ai-bids",
            )
        )
    if ai is not None and settings.live:
        # Every model role the live nodes run by default, together, so the replay scores what
        # runs live and not only each role alone, bid offers included.
        live_report = AgentRunReport("replay-live", settings.deployment, start_at)
        alerts_of["agents-live"] = zone_alerts(ai[0])
        policies.append(
            agent_policy(
                PlanReviewer(ai[0], report=live_report),
                report=live_report,
                awards=TradeAwards(
                    AskerTradeAdvisor(ai[0]), InlineQueue(), timedelta(seconds=cycle_seconds)
                ),
                alerts=alerts_of["agents-live"],
                name="agents-live",
                loans=truck_loans(AskerLoanAdvisor(ai[0])),
                limits=bid_limits(AskerBidAdvisor(ai[0])),
            )
        )
    results = []
    for policy in policies:
        result = simulator.run(replay, policy)
        if isinstance(policy, AgentPolicy):
            result = replace(
                result,
                stale_trades=policy.stale_trades,
                truck_loans=policy.truck_loans,
                decisions=policy.decisions(),
            )
        if result.policy in alerts_of:
            result = replace(result, zone_alerts=len(alerts_of[result.policy].raised))
        logger.info(
            "%s: %d empty and %d full station-minutes, %d failed trips, %d bikes moved",
            result.policy,
            result.empty_minutes,
            result.full_minutes,
            result.failed_rentals + result.failed_returns,
            result.bikes_moved,
        )
        results.append(result)
    return ReplayReport(
        deployment=settings.deployment,
        generated_at=datetime.now(UTC),
        window_start=start_at,
        window_end=end_at,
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
            "moves_per_truck": settings.moves_per_truck,
            "route_max_minutes": settings.route_max_minutes,
            "metro_stations": len(metro),
            "model": None if ai is None else ai[0].label,
            "loan_advice": settings.loan_advice,
            "bid_advice": settings.bid_advice,
            "bid_hold_back_percent": settings.bid_hold_back_percent,
            "live": settings.live,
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
        trade_advice=None
        if trade_report is None
        else {
            # Trades that ran are counted per policy in its result, since only the
            # simulator knows which awards found a truck.
            key: value
            for key, value in trade_report.to_dict(datetime.now(UTC))["contract_net"].items()
            if key not in ("traded_moves", "traded_bikes")
        },
        bid_advice=None
        if bid_report is None
        else {
            key: value
            for key, value in bid_report.to_dict(datetime.now(UTC))["contract_net"].items()
            if key not in ("traded_moves", "traded_bikes")
        },
        live_advice=None if live_report is None else _live_advice(live_report),
    )


def _live_advice(report: AgentRunReport) -> dict[str, dict[str, int]]:
    """The agents-live policy's model reviews and contract-net counts, for its report.

    Args:
        report: The policy's run report.

    Returns:
        Its plan reviews, and its contract-net calls, bids and awards by model and by rule.
        Trades that ran are counted in the policy's result, as for agents-ai-trades.
    """
    counts = report.to_dict(datetime.now(UTC))
    return {
        "plan_review": dict(counts["plan_review"]),
        "contract_net": {
            key: value
            for key, value in counts["contract_net"].items()
            if key not in ("traded_moves", "traded_bikes")
        },
    }


def judge_anomalies() -> None:
    """Judge a model-compare report's verdicts against BIXI's own later flags, and report.

    Raises:
        SystemExit: If the report's window has not ended yet.
    """
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = JudgeSettings.from_env(os.environ)
    compared = json.loads((settings.results_dir / settings.report).read_text(encoding="utf-8"))
    # Reports from before started_at existed only have the time they were written, which is
    # after the verdicts, so a flag raised during that run counts as before them.
    verdicts_at = datetime.fromisoformat(compared.get("started_at") or compared["generated_at"])
    until = verdicts_at + timedelta(hours=settings.window_hours)
    if until > datetime.now(UTC):
        raise SystemExit(f"The window ends at {until.isoformat()}, so judge after that")
    request_log = JsonlRequestLog(settings.results_dir / "anomaly-judge.jsonl")
    connection = CassandraConnection(settings.cassandra)
    session = connection.open()
    try:
        source = CassandraOutcomeSource(
            session, LoggedReader(session, request_log, settings.read_concurrency)
        )
        outcomes = source.outcomes(source.station_ids(), verdicts_at, until)
    finally:
        connection.close()
        request_log.close()
    suspects = compared["suspects"]
    judge = AnomalyJudge()
    report = AnomalyJudgeReport(
        deployment=settings.deployment,
        generated_at=datetime.now(UTC),
        source_report=settings.report,
        verdicts_at=verdicts_at,
        window_hours=settings.window_hours,
        scores=judge.score(suspects, compared["models"], outcomes),
        base_rate=judge.base_rate(outcomes, {s["station_id"] for s in suspects}),
        suspects=suspects,
        outcomes=outcomes,
        verdicts={
            model["model"]: {v["station_id"]: v["kind"] for v in model.get("verdicts", ())}
            for model in compared["models"]
        },
    )
    logger.info("Wrote %s", report.write(settings.results_dir))


if __name__ == "__main__":
    main()
