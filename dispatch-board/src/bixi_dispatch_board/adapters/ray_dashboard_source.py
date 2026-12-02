"""Ray's nodes read from the Ray dashboard's state API."""

import json
import urllib.request
from collections.abc import Callable
from typing import Any

from bixi_dispatch_board.domain.ray_node import RayNode


class RayDashboardSource:
    """Asks the head's dashboard for its nodes over HTTP, with no Ray client installed."""

    def __init__(
        self,
        dashboard_url: str,
        timeout_seconds: float = 3.0,
        fetch: Callable[[str, float], bytes] | None = None,
    ) -> None:
        """Remember where the dashboard is.

        Args:
            dashboard_url: The dashboard's base URL, such as "http://10.0.0.1:8265".
            timeout_seconds: Time allowed for one request.
            fetch: Reads a URL within a timeout, replaced in tests.
        """
        self._url = dashboard_url.rstrip("/") + "/api/v0/nodes?detail=1&limit=1000"
        self._timeout = timeout_seconds
        self._fetch = fetch or _fetch

    def nodes(self) -> list[RayNode]:
        """Read the nodes.

        Returns:
            Every node Ray knows, alive or dead, ordered by address.

        Raises:
            OSError: If the dashboard cannot be reached.
            ValueError: If its answer cannot be read.
        """
        body = json.loads(self._fetch(self._url, self._timeout))
        try:
            rows = body["data"]["result"]["result"]
        except (KeyError, TypeError) as error:
            raise ValueError(f"Unexpected answer from the Ray dashboard: {error}") from error
        nodes = [_node(row) for row in rows]
        return sorted(nodes, key=lambda node: (not node.head, node.address))


def _node(row: dict[str, Any]) -> RayNode:
    """Convert one row of the state API.

    Args:
        row: The row.

    Returns:
        The node.
    """
    return RayNode(
        address=str(row.get("node_ip", "")),
        alive=row.get("state") == "ALIVE",
        head=bool(row.get("is_head_node")),
        cpus=float((row.get("resources_total") or {}).get("CPU", 0)),
    )


def _fetch(url: str, timeout_seconds: float) -> bytes:
    """Read a URL.

    Args:
        url: The URL.
        timeout_seconds: Time allowed.

    Returns:
        The response body.
    """
    with urllib.request.urlopen(url, timeout=timeout_seconds) as response:
        return response.read()
