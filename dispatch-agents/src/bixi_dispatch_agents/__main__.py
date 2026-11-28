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
from bixi_common.services.role_runner import RoleRunner

from bixi_dispatch_agents.adapters.cassandra_plan_sink import CassandraPlanSink
from bixi_dispatch_agents.adapters.cassandra_tender_store import CassandraTenderStore
from bixi_dispatch_agents.adapters.cassandra_zone_source import CassandraZoneSource
from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.zone_map import ZoneMap
from bixi_dispatch_agents.services.contract_net import ContractNet
from bixi_dispatch_agents.services.lease_manager import LeaseManager
from bixi_dispatch_agents.services.move_planner import MovePlanner
from bixi_dispatch_agents.services.zone_agent import ZoneAgent
from bixi_dispatch_agents.settings import AgentSettings

logger = logging.getLogger(__name__)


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
    leases = LeaseManager(
        CassandraLeaseStore(session, reader),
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
    agent = ZoneAgent(
        CassandraZoneSource(session, reader),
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
    # On a cluster node the agent announces itself, so the node registry lists it.
    if roles.node_id is not None:
        RoleRunner(
            "dispatch-agent",
            roles.node_id,
            CassandraNodeRegistry(session, reader),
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
        leases.release_all()
        path = report.write(settings.results_dir, datetime.now(UTC))
        logger.info("Wrote the run report to %s", path)
        connection.close()
        request_log.close()


if __name__ == "__main__":
    main()
