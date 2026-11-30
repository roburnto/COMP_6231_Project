"""Keeping the Cluster View's content up to date."""

import logging
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from bixi_common.ports.node_registry import NodeRegistry

from bixi_dispatch_board.domain.cluster_snapshot import ClusterSnapshot
from bixi_dispatch_board.ports.cluster_source import ClusterSource

logger = logging.getLogger(__name__)


class ClusterRefresher:
    """Combines the ring, the node registry and this board's recent requests."""

    def __init__(
        self,
        source: ClusterSource,
        registry: NodeRegistry,
        counts: Callable[[], Mapping[str, Mapping[str, Any]]],
        window_seconds: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Initialize the refresher with no content yet.

        Args:
            source: Where the ring is read from.
            registry: Where node roles are read from.
            counts: This board's recent requests by consistency level.
            window_seconds: Length of the window the counts cover.
            clock: Current UTC time.
        """
        self._source = source
        self._registry = registry
        self._counts = counts
        self._window_seconds = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._snapshot: ClusterSnapshot | None = None

    def snapshot(self) -> ClusterSnapshot | None:
        """Return the latest content.

        Returns:
            The snapshot from the latest refresh, or None before the first one finishes.
        """
        with self._lock:
            return self._snapshot

    def refresh(self) -> ClusterSnapshot:
        """Read everything once.

        Returns:
            The new snapshot. If the registry cannot be read, its nodes are None.
        """
        nodes = self._registry.nodes()
        snapshot = ClusterSnapshot(
            generated_at=self._clock(),
            hosts=tuple(self._source.hosts()),
            nodes=None if nodes is None else tuple(nodes),
            requests=self._counts(),
            window_seconds=self._window_seconds,
        )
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
                logger.exception("Cluster refresh failed")
            elapsed = (self._clock() - started).total_seconds()
            stop.wait(max(0.0, interval_seconds - elapsed))
