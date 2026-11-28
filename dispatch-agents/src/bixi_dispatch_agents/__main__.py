"""Wiring for a dispatch agent."""

import logging
import os
import signal
import threading
from datetime import UTC, datetime

from bixi_common.adapters.cassandra_connection import CassandraConnection
from bixi_common.adapters.cassandra_lease_store import CassandraLeaseStore
from bixi_common.adapters.cassandra_node_registry import CassandraNodeRegistry
from bixi_common.adapters.jsonl_request_log import JsonlRequestLog
from bixi_common.adapters.logged_reader import LoggedReader
from bixi_common.domain.role_settings import RoleSettings
from bixi_common.services.role_lease import RoleLease
from bixi_common.services.role_runner import RoleRunner

from bixi_dispatch_agents.adapters.cassandra_anomaly_store import CassandraAnomalyStore
from bixi_dispatch_agents.adapters.cassandra_plan_sink import CassandraPlanSink
from bixi_dispatch_agents.adapters.cassandra_tender_store import CassandraTenderStore
from bixi_dispatch_agents.adapters.cassandra_zone_source import CassandraZoneSource
from bixi_dispatch_agents.adapters.ollama_chat_model import OllamaChatModel
from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.zone_map import ZoneMap
from bixi_dispatch_agents.services.anomaly_agent import AnomalyAgent
from bixi_dispatch_agents.services.anomaly_investigator import AnomalyInvestigator
from bixi_dispatch_agents.services.contract_net import ContractNet
from bixi_dispatch_agents.services.lease_manager import LeaseManager
from bixi_dispatch_agents.services.model_announcer import ModelAnnouncer
from bixi_dispatch_agents.services.move_planner import MovePlanner
from bixi_dispatch_agents.services.suspect_finder import SuspectFinder
from bixi_dispatch_agents.services.zone_agent import ZoneAgent
from bixi_dispatch_agents.settings import AgentSettings

logger = logging.getLogger(__name__)

ANOMALY_ROLE = "anomaly"
STOP_WAIT_SECONDS = 3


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
    contract_net = ContractNet(
        CassandraTenderStore(session, reader),
        report,
        settings.truck_capacity,
        settings.max_move_m,
        settings.calls_per_zone,
        settings.cycle_seconds,
        settings.tender_ttl_seconds,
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
    )
    stop = threading.Event()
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
    # Every agent competes for the anomaly role, and only its holder investigates.
    anomaly_role = RoleRunner(
        ANOMALY_ROLE,
        node_id,
        registry,
        roles.interval_seconds,
        roles.ttl_seconds,
        lease=RoleLease(lease_store, ANOMALY_ROLE, settings.agent_id, roles.ttl_seconds),
    )
    anomaly_role.start(stop)
    anomaly = AnomalyAgent(
        CassandraAnomalyStore(session, reader),
        zone_source,
        registry,
        SuspectFinder(
            settings.anomaly_stuck_hours,
            settings.anomaly_quiet_hours,
            settings.anomaly_busy_trips,
            settings.anomaly_max_suspects,
        ),
        AnomalyInvestigator(settings.llm_max_steps),
        lambda url: OllamaChatModel(url, settings.llm_model, settings.llm_timeout_seconds),
        report,
        anomaly_role.active,
        node_id,
        settings.anomaly_cycle_seconds,
        settings.forecast_hour,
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
        # The role thread releases the anomaly lease once it sees the stop.
        anomaly_role.join(STOP_WAIT_SECONDS)
        # Docker kills the container 10 s after asking it to stop, so an investigation still
        # waiting on the model is abandoned rather than allowed to lose the run report.
        anomaly_thread.join(STOP_WAIT_SECONDS)
        leases.release_all()
        path = report.write(settings.results_dir, datetime.now(UTC))
        logger.info("Wrote the run report to %s", path)
        connection.close()
        request_log.close()


if __name__ == "__main__":
    main()
