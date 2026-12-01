"""HTTP server that holds what the board's request handler needs."""

from http.server import ThreadingHTTPServer

from bixi_dispatch_board.adapters.board_request_handler import BoardRequestHandler
from bixi_dispatch_board.ports.cluster_source import ClusterSource
from bixi_dispatch_board.services.agent_refresher import AgentRefresher
from bixi_dispatch_board.services.board_refresher import BoardRefresher
from bixi_dispatch_board.services.cluster_refresher import ClusterRefresher


class BoardHttpServer(ThreadingHTTPServer):
    """Serves the board, the Cluster View and the Agent View, each from its own refresher.

    Attributes:
        refresher: Source of the latest board snapshot.
        page: The board page, as bytes.
        cluster_refresher: Source of the latest cluster snapshot.
        cluster_source: Answers replica lookups.
        cluster_page: The Cluster View page, as bytes.
        agent_refresher: Source of the latest agent snapshot.
        agents_page: The Agent View page, as bytes.
    """

    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        refresher: BoardRefresher,
        page: bytes,
        cluster_refresher: ClusterRefresher,
        cluster_source: ClusterSource,
        cluster_page: bytes,
        agent_refresher: AgentRefresher,
        agents_page: bytes,
    ) -> None:
        """Bind the server.

        Args:
            address: Host and port to listen on.
            refresher: Source of the latest board snapshot.
            page: The board page.
            cluster_refresher: Source of the latest cluster snapshot.
            cluster_source: Answers replica lookups.
            cluster_page: The Cluster View page.
            agent_refresher: Source of the latest agent snapshot.
            agents_page: The Agent View page.
        """
        super().__init__(address, BoardRequestHandler)
        self.refresher = refresher
        self.page = page
        self.cluster_refresher = cluster_refresher
        self.cluster_source = cluster_source
        self.cluster_page = cluster_page
        self.agent_refresher = agent_refresher
        self.agents_page = agents_page
