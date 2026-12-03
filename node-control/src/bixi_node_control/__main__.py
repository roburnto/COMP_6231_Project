"""Wiring for node control."""

import logging
import os
import signal
import threading

from bixi_common.adapters.cassandra_connection import CassandraConnection
from bixi_common.adapters.cassandra_node_registry import CassandraNodeRegistry
from bixi_common.adapters.jsonl_request_log import JsonlRequestLog
from bixi_common.adapters.logged_reader import LoggedReader
from bixi_common.domain.role_settings import RoleSettings
from bixi_common.services.role_runner import RoleRunner

from bixi_node_control.adapters.control_http_server import ControlHttpServer
from bixi_node_control.adapters.docker_engine import DockerEngine
from bixi_node_control.adapters.driver_ring_view import DriverRingView
from bixi_node_control.adapters.jsonl_audit_log import JsonlAuditLog
from bixi_node_control.adapters.nodetool_ring_changes import NodetoolRingChanges
from bixi_node_control.services.node_controller import NodeController, actions_for
from bixi_node_control.settings import ControlSettings

logger = logging.getLogger(__name__)


def main() -> None:
    """Serve this node's actions until stopped, announcing the service in node_registry."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = ControlSettings.from_env(os.environ)
    roles = RoleSettings.from_env(os.environ)
    request_log = JsonlRequestLog(
        settings.results_dir / f"node-control-{settings.node_number}.jsonl"
    )
    connection = CassandraConnection(settings.cassandra)
    session = connection.open()
    reader = LoggedReader(session, request_log, 4)
    registry = CassandraNodeRegistry(session, reader)
    engine = DockerEngine(settings.docker_socket)
    controller = NodeController(
        settings.node_id,
        actions_for(settings.node_number, settings.allow_leave and not settings.protected),
        engine,
        DriverRingView(session),
        JsonlAuditLog(settings.results_dir / f"console-{settings.node_number}.jsonl"),
        settings.protected,
        changes=NodetoolRingChanges(engine),
    )
    server = ControlHttpServer((settings.bind_address, settings.port), controller)
    stop = threading.Event()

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
    # The console finds each node's control URL in node_registry, never by a fixed address.
    if settings.public_url is not None:
        RoleRunner(
            "node-control",
            settings.node_id,
            registry,
            roles.interval_seconds,
            roles.ttl_seconds,
            capabilities={"control_url": settings.public_url},
        ).start(stop)
    logger.info(
        "Serving node control for %s on port %d at %s%s",
        settings.node_id,
        settings.port,
        settings.public_url or "no announced URL",
        ", protected" if settings.protected else "",
    )
    try:
        server.serve_forever()
    finally:
        stop.set()
        server.server_close()
        connection.close()
        request_log.close()


if __name__ == "__main__":
    main()
