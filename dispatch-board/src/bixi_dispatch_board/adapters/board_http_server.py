"""HTTP server that holds what the board's request handler needs."""

from http.server import ThreadingHTTPServer
from pathlib import Path

from bixi_dispatch_board.adapters.board_request_handler import BoardRequestHandler
from bixi_dispatch_board.adapters.static_assets import StaticAssets
from bixi_dispatch_board.ports.cluster_source import ClusterSource
from bixi_dispatch_board.services.agent_refresher import AgentRefresher
from bixi_dispatch_board.services.board_refresher import BoardRefresher
from bixi_dispatch_board.services.cluster_refresher import ClusterRefresher
from bixi_dispatch_board.services.ray_refresher import RayRefresher
from bixi_dispatch_board.services.snapshot_hub import SnapshotHub


class BoardHttpServer(ThreadingHTTPServer):
    """Serves the board, the Cluster View, the Agent View and the demo console.

    Attributes:
        refresher: Source of the latest board snapshot.
        page: The board page, as bytes.
        cluster_refresher: Source of the latest cluster snapshot.
        cluster_source: Answers replica lookups.
        cluster_page: The Cluster View page, as bytes.
        agent_refresher: Source of the latest agent snapshot.
        agents_page: The Agent View page, as bytes.
        ray_refresher: Source of the latest Ray nodes.
        demo_page: The demo console page, as bytes.
        assets: The stylesheet, script and fonts the pages load.
        hub: Announces each new snapshot to the pages' live streams.
        basemap: The street map's PMTiles file, or None without one.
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
        ray_refresher: RayRefresher,
        demo_page: bytes,
        assets: StaticAssets,
        hub: SnapshotHub,
        basemap: Path | None = None,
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
            ray_refresher: Source of the latest Ray nodes.
            demo_page: The demo console page.
            assets: The stylesheet, script and fonts the pages load.
            hub: Announces each new snapshot to the pages' live streams.
            basemap: The street map's PMTiles file, or None without one.
        """
        super().__init__(address, BoardRequestHandler)
        self.refresher = refresher
        self.page = page
        self.cluster_refresher = cluster_refresher
        self.cluster_source = cluster_source
        self.cluster_page = cluster_page
        self.agent_refresher = agent_refresher
        self.agents_page = agents_page
        self.ray_refresher = ray_refresher
        self.demo_page = demo_page
        self.assets = assets
        self.hub = hub
        self.basemap = basemap
