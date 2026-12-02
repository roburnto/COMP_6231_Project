"""Keeping the Ray cluster's nodes up to date for the demo console."""

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime

from bixi_dispatch_board.domain.ray_snapshot import RaySnapshot
from bixi_dispatch_board.ports.ray_source import RaySource

logger = logging.getLogger(__name__)


class RayRefresher:
    """Reads Ray's nodes, or records why it could not."""

    def __init__(
        self,
        source: RaySource | None,
        dashboard_url: str | None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Initialize the refresher with no content yet.

        Args:
            source: Where the nodes are read from, or None if no dashboard is set.
            dashboard_url: The dashboard's base URL, shown on the page.
            clock: Current UTC time.
        """
        self._source = source
        self._dashboard_url = dashboard_url
        self._clock = clock
        self._lock = threading.Lock()
        self._snapshot: RaySnapshot | None = None

    def snapshot(self) -> RaySnapshot | None:
        """Return the latest content.

        Returns:
            The snapshot from the latest refresh, or None before the first one finishes.
        """
        with self._lock:
            return self._snapshot

    def refresh(self) -> RaySnapshot:
        """Read once.

        Returns:
            The new snapshot. If the nodes cannot be read, its nodes are None with the reason.
        """
        if self._source is None:
            snapshot = RaySnapshot(self._clock(), None, None, "RAY_ADDRESS is not set")
        else:
            try:
                nodes = tuple(self._source.nodes())
                snapshot = RaySnapshot(self._clock(), self._dashboard_url, nodes)
            # The head may be down or restarting, and the page must show why.
            except (OSError, ValueError) as error:
                snapshot = RaySnapshot(self._clock(), self._dashboard_url, None, str(error))
        with self._lock:
            self._snapshot = snapshot
        return snapshot

    def run(self, stop: threading.Event, interval_seconds: float) -> None:
        """Refresh repeatedly until asked to stop.

        Args:
            stop: Set to end the loop.
            interval_seconds: Time between the starts of two refreshes.
        """
        while not stop.is_set():
            started = self._clock()
            try:
                self.refresh()
            # The page must keep serving, so an unexpected fault is logged and retried.
            except Exception:
                logger.exception("Ray refresh failed")
            elapsed = (self._clock() - started).total_seconds()
            stop.wait(max(0.0, interval_seconds - elapsed))
