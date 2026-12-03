"""Wiring for the dispatch board."""

import logging
import os
import signal
import threading
from importlib.resources import files

from bixi_common.adapters.cassandra_connection import CassandraConnection
from bixi_common.adapters.cassandra_node_registry import CassandraNodeRegistry
from bixi_common.adapters.jsonl_request_log import JsonlRequestLog
from bixi_common.adapters.logged_reader import LoggedReader
from bixi_common.domain.role_settings import RoleSettings
from bixi_common.services.role_runner import RoleRunner

from bixi_dispatch_board.adapters.board_http_server import BoardHttpServer
from bixi_dispatch_board.adapters.cassandra_agent_source import CassandraAgentSource
from bixi_dispatch_board.adapters.cassandra_board_source import CassandraBoardSource
from bixi_dispatch_board.adapters.driver_cluster_source import DriverClusterSource
from bixi_dispatch_board.adapters.ray_dashboard_source import RayDashboardSource
from bixi_dispatch_board.adapters.static_assets import StaticAssets
from bixi_dispatch_board.adapters.tallying_request_log import TallyingRequestLog
from bixi_dispatch_board.adapters.topology_listener import TopologyListener
from bixi_dispatch_board.services.agent_refresher import AgentRefresher
from bixi_dispatch_board.services.board_refresher import BoardRefresher
from bixi_dispatch_board.services.cluster_refresher import ClusterRefresher
from bixi_dispatch_board.services.ray_refresher import RayRefresher
from bixi_dispatch_board.services.refresh_loop import RefreshLoop
from bixi_dispatch_board.services.snapshot_hub import SnapshotHub
from bixi_dispatch_board.settings import BoardSettings

logger = logging.getLogger(__name__)


def main() -> None:
    """Serve the board until stopped, refreshing it in the background."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = BoardSettings.from_env(os.environ)
    static = files("bixi_dispatch_board").joinpath("static")
    page = static.joinpath("board.html").read_bytes()
    cluster_page = static.joinpath("cluster.html").read_bytes()
    agents_page = static.joinpath("agents.html").read_bytes()
    demo_page = static.joinpath("demo.html").read_bytes()
    assets = StaticAssets.load(static.joinpath("assets"))
    roles = RoleSettings.from_env(os.environ)
    # Every node serves the board, so each node keeps its own request log.
    log_name = "dispatch-board" if roles.node_id is None else f"dispatch-board-{roles.node_id}"
    file_log = JsonlRequestLog(settings.results_dir / f"{log_name}.jsonl")
    # The Cluster View counts this board's own requests by consistency level.
    request_log = TallyingRequestLog(file_log)
    connection = CassandraConnection(settings.cassandra)
    session = connection.open()
    reader = LoggedReader(session, request_log, settings.read_concurrency)
    source = CassandraBoardSource(session, reader)
    refresher = BoardRefresher(source, settings.top, settings.forecast_hour)
    registry = CassandraNodeRegistry(session, reader)
    cluster_source = DriverClusterSource(session, settings.keyspace)
    cluster_refresher = ClusterRefresher(
        cluster_source, registry, request_log.counts, request_log.window_seconds
    )
    agent_refresher = AgentRefresher(CassandraAgentSource(session, reader))
    dashboard = settings.ray_dashboard_url
    ray_refresher = RayRefresher(
        None if dashboard is None else RayDashboardSource(dashboard), dashboard
    )
    hub = SnapshotHub()
    server = BoardHttpServer(
        ("0.0.0.0", settings.port),
        refresher,
        page,
        cluster_refresher,
        cluster_source,
        cluster_page,
        agent_refresher,
        agents_page,
        ray_refresher,
        demo_page,
        assets,
        hub,
        settings.basemap,
    )
    if not settings.basemap.is_file():
        logger.info("No street map at %s, so the map shows stations only", settings.basemap)
    stop = threading.Event()
    loops = {
        "board": RefreshLoop("board", refresher.refresh, hub, settings.refresh_seconds),
        "cluster": RefreshLoop(
            "cluster", cluster_refresher.refresh, hub, settings.cluster_refresh_seconds
        ),
        "agents": RefreshLoop(
            "agents", agent_refresher.refresh, hub, settings.cluster_refresh_seconds
        ),
        "ray": RefreshLoop("ray", ray_refresher.refresh, hub, settings.cluster_refresh_seconds),
    }

    def topology_changed() -> None:
        """Refresh the ring, and the board whose read level a down node changes, at once."""
        loops["cluster"].wake()
        loops["board"].wake()

    session.cluster.register_listener(TopologyListener(topology_changed))
    workers = [
        threading.Thread(target=loop.run, args=(stop,), name=f"{topic}-refresh")
        for topic, loop in loops.items()
    ]

    def shut_down(_signum: int, _frame: object) -> None:
        """Stop serving when Docker stops the container.

        Args:
            _signum: The signal received.
            _frame: The interrupted frame.
        """
        stop.set()
        # shutdown waits for serve_forever, so it must run on another thread.
        threading.Thread(target=server.shutdown).start()

    signal.signal(signal.SIGTERM, shut_down)
    signal.signal(signal.SIGINT, shut_down)
    for worker in workers:
        worker.start()
    # On a cluster node every node serves the board, and announces the port it serves on.
    # Its address lets the pages name each host in the ring by its node.
    if roles.node_id is not None:
        capabilities = {"board_port": str(settings.port)}
        if settings.node_ip is not None:
            capabilities["address"] = settings.node_ip
        # The pages show this name in place of the address, so nothing sensitive is projected.
        if settings.node_label is not None:
            capabilities["label"] = settings.node_label
        RoleRunner(
            "dispatch-board",
            roles.node_id,
            registry,
            roles.interval_seconds,
            roles.ttl_seconds,
            capabilities=capabilities,
        ).start(stop)
    logger.info(
        "Serving the board on port %d (%s), forecast hour %s",
        settings.port,
        settings.deployment,
        settings.forecast_hour or "current",
    )
    try:
        server.serve_forever()
    finally:
        stop.set()
        for worker in workers:
            worker.join()
        server.server_close()
        connection.close()
        file_log.close()


if __name__ == "__main__":
    main()
