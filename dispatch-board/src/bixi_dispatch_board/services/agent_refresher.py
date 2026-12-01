"""Keeping the Agent View's content up to date, falling back to ONE when QUORUM fails."""

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from bixi_dispatch_board.domain.agent_snapshot import AgentSnapshot
from bixi_dispatch_board.ports.agent_source import AgentSource
from bixi_dispatch_board.ports.board_read_error import BoardReadError

logger = logging.getLogger(__name__)

MONTREAL = ZoneInfo("America/Montreal")


class AgentRefresher:
    """Reads at QUORUM, or at ONE with a stale marker, like the board."""

    def __init__(
        self,
        source: AgentSource,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Initialize the refresher with no content yet.

        Args:
            source: Where the rows are read from.
            clock: Current UTC time.
        """
        self._source = source
        self._clock = clock
        self._lock = threading.Lock()
        self._snapshot: AgentSnapshot | None = None

    def snapshot(self) -> AgentSnapshot | None:
        """Return the latest content.

        Returns:
            The snapshot from the latest refresh, or None before the first one finishes.
        """
        with self._lock:
            return self._snapshot

    def refresh(self) -> AgentSnapshot | None:
        """Read once, trying QUORUM first so the page recovers on its own.

        Returns:
            The new snapshot. If both levels fail, the previous one marked as stale, or None
            if there is none yet.
        """
        now = self._clock()
        day = now.astimezone(MONTREAL).date()
        errors = []
        snapshot = None
        for consistency in ("QUORUM", "ONE"):
            try:
                snapshot = self._source.read(consistency, day, now)
                if errors:
                    snapshot = snapshot.marked_stale("; ".join(errors))
                break
            except BoardReadError as error:
                errors.append(f"{consistency}: {error}")
                logger.warning("Agent read at %s failed: %s", consistency, error)
        if snapshot is None:
            previous = self.snapshot()
            snapshot = None if previous is None else previous.marked_stale("; ".join(errors))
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
                logger.exception("Agent refresh failed")
            elapsed = (self._clock() - started).total_seconds()
            stop.wait(max(0.0, interval_seconds - elapsed))
