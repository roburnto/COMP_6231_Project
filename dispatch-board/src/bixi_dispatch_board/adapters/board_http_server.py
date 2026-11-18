"""HTTP server that holds what the board's request handler needs."""

from http.server import ThreadingHTTPServer

from bixi_dispatch_board.adapters.board_request_handler import BoardRequestHandler
from bixi_dispatch_board.services.board_refresher import BoardRefresher


class BoardHttpServer(ThreadingHTTPServer):
    """Serves the board page and its JSON from one refresher.

    Attributes:
        refresher: Source of the latest snapshot.
        page: The HTML page, as bytes.
    """

    daemon_threads = True

    def __init__(self, address: tuple[str, int], refresher: BoardRefresher, page: bytes) -> None:
        """Bind the server.

        Args:
            address: Host and port to listen on.
            refresher: Source of the latest snapshot.
            page: The HTML page.
        """
        super().__init__(address, BoardRequestHandler)
        self.refresher = refresher
        self.page = page
