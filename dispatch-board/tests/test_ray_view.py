"""Tests for reading Ray's nodes for the demo console."""

import json
from datetime import UTC, datetime

from bixi_dispatch_board.adapters.ray_dashboard_source import RayDashboardSource
from bixi_dispatch_board.domain.ray_node import RayNode
from bixi_dispatch_board.services.ray_refresher import RayRefresher
from bixi_dispatch_board.settings import BoardSettings

NOW = datetime(2026, 12, 2, 20, tzinfo=UTC)

# The shape of Ray 2.58's /api/v0/nodes answer, trimmed to the fields read.
ANSWER = {
    "result": True,
    "msg": "",
    "data": {
        "result": {
            "total": 3,
            "result": [
                {
                    "node_ip": "100.95.72.118",
                    "state": "DEAD",
                    "is_head_node": False,
                    "resources_total": {"CPU": 2.0},
                },
                {
                    "node_ip": "100.78.168.35",
                    "state": "ALIVE",
                    "is_head_node": True,
                    "resources_total": {"memory": 1.0},
                },
                {
                    "node_ip": "100.82.23.124",
                    "state": "ALIVE",
                    "is_head_node": False,
                    "resources_total": {"CPU": 4.0},
                },
            ],
        }
    },
}


def test_source_reads_every_node_with_the_head_first() -> None:
    """Dead nodes stay listed, so a stopped worker shows as dead rather than vanishing."""
    urls: list[str] = []

    def fetch(url: str, timeout: float) -> bytes:
        """Record the URL and answer like Ray.

        Args:
            url: The URL asked for.
            timeout: The timeout given.

        Returns:
            The answer.
        """
        urls.append(url)
        return json.dumps(ANSWER).encode()

    nodes = RayDashboardSource("http://100.78.168.35:8265/", fetch=fetch).nodes()

    assert urls == ["http://100.78.168.35:8265/api/v0/nodes?detail=1&limit=1000"]
    assert nodes == [
        RayNode("100.78.168.35", True, True, 0.0),
        RayNode("100.82.23.124", True, False, 4.0),
        RayNode("100.95.72.118", False, False, 2.0),
    ]


def test_refresher_counts_alive_workers_and_reports_failures() -> None:
    """Only alive nodes with CPUs count as workers, and an unreachable head is explained."""

    class Source:
        """Answers like Ray, or fails like an unreachable head."""

        failing = False

        def nodes(self) -> list[RayNode]:
            """Read the nodes.

            Returns:
                The nodes in the answer.

            Raises:
                OSError: If failing.
            """
            if self.failing:
                raise OSError("Connection refused")
            return RayDashboardSource(
                "http://h:8265", fetch=lambda u, t: json.dumps(ANSWER).encode()
            ).nodes()

    source = Source()
    refresher = RayRefresher(source, "http://h:8265", clock=lambda: NOW)

    assert refresher.refresh().to_dict()["workers_alive"] == 1
    source.failing = True
    failed = refresher.refresh().to_dict()
    assert failed["nodes"] is None
    assert failed["workers_alive"] is None
    assert failed["error"] == "Connection refused"
    assert refresher.snapshot().error == "Connection refused"


def test_refresher_without_a_dashboard_says_why() -> None:
    """A board with no RAY_ADDRESS serves an explanation instead of failing."""
    snapshot = RayRefresher(None, None, clock=lambda: NOW).refresh()

    assert snapshot.nodes is None
    assert snapshot.error == "RAY_ADDRESS is not set"


def test_dashboard_url_comes_from_ray_address() -> None:
    """The dashboard is on the head that RAY_ADDRESS names, on port 8265 by default."""
    base = {"CASSANDRA_CONTACT_POINTS": "a"}

    assert BoardSettings.from_env(base).ray_dashboard_url is None
    assert BoardSettings.from_env({**base, "RAY_ADDRESS": "auto"}).ray_dashboard_url is None
    assert (
        BoardSettings.from_env({**base, "RAY_ADDRESS": "100.78.168.35:6379"}).ray_dashboard_url
        == "http://100.78.168.35:8265"
    )
    assert (
        BoardSettings.from_env(
            {**base, "RAY_ADDRESS": "ray-head:6379", "RAY_DASHBOARD_PORT": "9000"}
        ).ray_dashboard_url
        == "http://ray-head:9000"
    )
    assert BoardSettings.from_env({**base, "NODE_IP": " 100.1.2.3 "}).node_ip == "100.1.2.3"
