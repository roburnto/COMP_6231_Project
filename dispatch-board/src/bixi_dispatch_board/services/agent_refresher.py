"""Keeping the Agent View's content up to date, falling back to ONE when QUORUM fails."""

import logging
import threading
from collections.abc import Callable
from dataclasses import replace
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
        # Zones seen with a holder at least once, so one that loses its holder stays listed.
        self._known_zones: set[str] = set()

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
        if snapshot is not None:
            snapshot = self._with_unheld_zones(snapshot)
        with self._lock:
            self._snapshot = snapshot
        return snapshot

    def _with_unheld_zones(self, snapshot: AgentSnapshot) -> AgentSnapshot:
        """List a zone whose lease has expired as unclaimed, rather than leaving it out.

        An expired lease has no row, so the scan alone cannot tell a zone nobody holds from a
        zone that does not exist. The zones seen so far fill the gap.

        Args:
            snapshot: The snapshot read.

        Returns:
            The snapshot with every known zone, those without a lease having no holder.
        """
        held = {z["zone"] for z in snapshot.zones}
        self._known_zones |= {z["zone"] for z in snapshot.zones if z["holder"]}
        missing = sorted(self._known_zones - held)
        if not missing:
            return snapshot
        unheld = [{"zone": name, "holder": None, "ttl": None} for name in missing]
        zones = sorted([*snapshot.zones, *unheld], key=lambda z: z["zone"])
        return replace(snapshot, zones=zones)
