"""Wiring for the dispatch board."""

import logging
import os
import signal
import threading
from importlib.resources import files

from bixi_common.adapters.cassandra_connection import CassandraConnection
from bixi_common.adapters.jsonl_request_log import JsonlRequestLog
from bixi_common.adapters.logged_reader import LoggedReader

from bixi_dispatch_board.adapters.board_http_server import BoardHttpServer
from bixi_dispatch_board.adapters.cassandra_board_source import CassandraBoardSource
from bixi_dispatch_board.services.board_refresher import BoardRefresher
from bixi_dispatch_board.settings import BoardSettings

logger = logging.getLogger(__name__)


def main() -> None:
    """Serve the board until stopped, refreshing it in the background."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = BoardSettings.from_env(os.environ)
    page = files("bixi_dispatch_board").joinpath("static/board.html").read_bytes()
    request_log = JsonlRequestLog(settings.results_dir / "dispatch-board.jsonl")
    connection = CassandraConnection(settings.cassandra)
    session = connection.open()
    reader = LoggedReader(session, request_log, settings.read_concurrency)
    source = CassandraBoardSource(session, reader)
    refresher = BoardRefresher(source, settings.top, settings.forecast_hour)
    server = BoardHttpServer(("0.0.0.0", settings.port), refresher, page)
    stop = threading.Event()
    worker = threading.Thread(
        target=refresher.run, args=(stop, settings.refresh_seconds), name="board-refresh"
    )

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
    worker.start()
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
        worker.join()
        server.server_close()
        connection.close()
        request_log.close()


if __name__ == "__main__":
    main()
