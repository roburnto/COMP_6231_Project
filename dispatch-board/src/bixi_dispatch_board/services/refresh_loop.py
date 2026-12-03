"""Runs one refresher on an interval, or at once when woken."""

import logging
import threading
import time
from collections.abc import Callable

from bixi_dispatch_board.services.snapshot_hub import SnapshotHub

logger = logging.getLogger(__name__)


class RefreshLoop:
    """Refreshes on an interval, publishes each new snapshot, and can be woken early.

    A node going down is the moment the demo shows, so the driver's topology events wake the
    loop instead of leaving the change to the next interval.
    """

    def __init__(
        self,
        topic: str,
        refresh: Callable[[], object],
        hub: SnapshotHub,
        interval_seconds: float,
        min_gap_seconds: float = 0.5,
    ) -> None:
        """Set up the loop.

        Args:
            topic: The topic published after each refresh, such as "cluster".
            refresh: Reads and stores one new snapshot.
            hub: Where new snapshots are announced.
            interval_seconds: Time between the starts of two refreshes when not woken.
            min_gap_seconds: Shortest time between two refreshes, so a burst of wakes runs once.
        """
        self.topic = topic
        self._refresh = refresh
        self._hub = hub
        self._interval = interval_seconds
        self._min_gap = min_gap_seconds
        self._woken = threading.Event()

    def wake(self) -> None:
        """Ask for a refresh now rather than at the next interval."""
        self._woken.set()

    def run_once(self) -> None:
        """Refresh once and publish, logging rather than raising a fault."""
        try:
            self._refresh()
        # The page must keep serving, so an unexpected fault is logged and retried.
        except Exception:
            logger.exception("%s refresh failed", self.topic)
            return
        self._hub.publish(self.topic)

    def run(self, stop: threading.Event) -> None:
        """Refresh until asked to stop.

        Args:
            stop: Set to end the loop. Waking the loop is not needed to stop it promptly.
        """
        while not stop.is_set():
            started = time.monotonic()
            self._woken.clear()
            self.run_once()
            elapsed = time.monotonic() - started
            if stop.wait(max(0.0, self._min_gap - elapsed)):
                return
            remaining = self._interval - (time.monotonic() - started)
            # Check for stop at least once a second while waiting to be woken.
            while remaining > 0 and not stop.is_set() and not self._woken.is_set():
                self._woken.wait(min(1.0, remaining))
                remaining = self._interval - (time.monotonic() - started)
